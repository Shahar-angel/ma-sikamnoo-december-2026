from uuid import UUID

from fastapi import APIRouter, Depends, Request

from app.api.deps import db, get_work_order, page
from app.core.auth import AuthUser, current_user
from app.core.errors import NOT_FOUND, AppError
from app.models.ai import AiStatus
from app.models.records import EventType, SourceType, Status
from app.models.work_order import COMPLETE_FROM, WorkOrderStatus, can_transition
from app.schemas.work_order import CompletionSummaryIn, WorkOrderIn, WorkOrderOut, WorkOrderPatch, WorkOrderRead
from app.schemas.records import EventOut, SummaryOut
from app.services import audit, bill, portal
from app.services import missing
from app.services.summary import load_rows, summarize
from app.services.wrap import profile_flags
from app.services.supabase import Supabase, eq

router = APIRouter(prefix="/work-orders", tags=["work-orders"])


@router.get("")
async def list_work_orders(status: WorkOrderStatus | None = None, p: dict = Depends(page), sb: Supabase = Depends(db)):
    params = {**p, "order": "created_at.desc,id.desc"}
    if status:
        params["status"] = eq(status)
    rows = await sb.select("work_orders", params)
    return {"items": [WorkOrderOut.model_validate(r) for r in rows], "limit": int(p["limit"]), "offset": int(p["offset"])}


@router.post("", response_model=WorkOrderOut, status_code=201)
async def create_work_order(body: WorkOrderIn, user: AuthUser = Depends(current_user), sb: Supabase = Depends(db)):
    # always a draft; another owner's customer fails the composite foreign key (422)
    return await sb.insert("work_orders", {**body.model_dump(mode="json"), "owner_id": str(user.id), "status": "draft"})


@router.get("/{work_order_id}", response_model=WorkOrderRead)
async def read_work_order(work_order_id: UUID, sb: Supabase = Depends(db)):
    job = await get_work_order(sb, work_order_id)
    return {**job, "missing": await missing.of_job(sb, job, (await profile_flags(sb))["diagnosis_enabled"])}


@router.patch("/{work_order_id}", response_model=WorkOrderOut)
async def patch_work_order(work_order_id: UUID, body: WorkOrderPatch, sb: Supabase = Depends(db)):
    current = await get_work_order(sb, work_order_id)
    old = WorkOrderStatus(current["status"])
    changes = body.changes()
    new = changes.get("status")
    if new == old:
        del changes["status"]
    elif new is not None and not can_transition(old, WorkOrderStatus(new)):
        raise AppError(409, "invalid_transition", "מעבר הסטטוס אינו מותר")
    if not changes:
        return current
    # conditional on the status we validated against: a concurrent change makes this match nothing
    rows = await sb.update("work_orders", {"id": eq(work_order_id), "status": eq(old)}, changes)
    if not rows:
        raise AppError(409, "status_changed", "סטטוס העבודה השתנה. רעננו ונסו שוב")
    return rows[0]


@router.get("/{work_order_id}/summary")
async def summary(work_order_id: UUID, sb: Supabase = Depends(db)):
    await get_work_order(sb, work_order_id)
    return SummaryOut.model_validate(summarize(*await load_rows(sb, work_order_id)))


@router.get("/{work_order_id}/bill")
async def get_bill(work_order_id: UUID, sb: Supabase = Depends(db)):
    await get_work_order(sb, work_order_id)
    return await bill.load(sb, work_order_id)


@router.post("/{work_order_id}/complete", response_model=WorkOrderOut)
async def complete(work_order_id: UUID, request: Request, user: AuthUser = Depends(current_user), sb: Supabase = Depends(db)):
    """Manual, professional only (the portal has no such route). Conditional on the status we validated."""
    wo = await get_work_order(sb, work_order_id)
    old = WorkOrderStatus(wo["status"])
    if old == WorkOrderStatus.awaiting_customer_approval:
        raise AppError(409, "awaiting_customer_approval", "אי אפשר לסיים עבודה בזמן שהלקוח מתבקש לאשר")
    if old not in COMPLETE_FROM:
        raise AppError(409, "invalid_transition", "מעבר הסטטוס אינו מותר")
    for table in ("work_agreements", "permissions", "change_requests"):
        if await sb.select(table, {"work_order_id": eq(work_order_id), "status": eq(Status.pending), "limit": "1"}):
            raise AppError(409, "pending_requests", "יש בקשות הממתינות להחלטת הלקוח. בטלו או המתינו להחלטה לפני סיום")
    rows = await sb.update("work_orders", {"id": eq(work_order_id), "status": eq(old)}, {"status": WorkOrderStatus.completed.value})
    if not rows:
        raise AppError(409, "status_changed", "סטטוס העבודה השתנה. רעננו ונסו שוב")
    await audit.record(request.app.state.sb, user.id, work_order_id, "professional", "work_order_completed", {"from": old.value})
    await portal.cap_links(request.app.state.sb, user.id, work_order_id)
    return rows[0]


@router.post("/{work_order_id}/completion-summary", response_model=EventOut, status_code=201)
async def completion_summary(work_order_id: UUID, body: CompletionSummaryIn, request: Request,
                             user: AuthUser = Depends(current_user), sb: Supabase = Depends(db)):
    """The text the professional confirmed becomes a customer-visible event. Nothing is sent."""
    wo = await get_work_order(sb, work_order_id)
    if wo["status"] != WorkOrderStatus.completed:
        raise AppError(409, "not_completed", "סיכום סיום אפשרי רק לעבודה שהושלמה")
    if body.ai_task_id:  # the user's own, finished, completion-summary draft for this job
        tasks = await sb.select("ai_tasks", {"id": eq(body.ai_task_id), "work_order_id": eq(work_order_id),
                                             "task_type": "eq.completion_summary", "status": eq(AiStatus.completed)})
        if not tasks:
            raise AppError(422, "invalid_reference", "טיוטת ה-AI אינה זמינה לעבודה זו")
    event = await sb.insert("work_events", {
        "owner_id": str(user.id), "work_order_id": str(work_order_id), "event_type": EventType.completion_summary.value,
        "description": body.text, "source_type": SourceType.professional_confirmed.value, "created_by": str(user.id)})
    if body.ai_task_id:
        await sb.update("ai_tasks", {"id": eq(body.ai_task_id), "status": eq(AiStatus.completed)}, {"status": AiStatus.confirmed.value})
    await audit.record(request.app.state.sb, user.id, work_order_id, "professional", "completion_summary_confirmed",
                       {"event_id": event["id"], "ai_task_id": str(body.ai_task_id) if body.ai_task_id else None})
    return event
