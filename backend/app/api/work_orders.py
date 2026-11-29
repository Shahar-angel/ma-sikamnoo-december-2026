from uuid import UUID

from fastapi import APIRouter, Depends

from app.api.deps import db, page
from app.core.auth import AuthUser, current_user
from app.core.errors import NOT_FOUND, AppError
from app.models.work_order import WorkOrderStatus, can_transition
from app.schemas.work_order import WorkOrderIn, WorkOrderOut, WorkOrderPatch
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


async def _get(sb: Supabase, work_order_id: UUID) -> dict:
    rows = await sb.select("work_orders", {"id": eq(work_order_id)})
    if not rows:
        raise NOT_FOUND
    return rows[0]


@router.get("/{work_order_id}", response_model=WorkOrderOut)
async def get_work_order(work_order_id: UUID, sb: Supabase = Depends(db)):
    return await _get(sb, work_order_id)


@router.patch("/{work_order_id}", response_model=WorkOrderOut)
async def patch_work_order(work_order_id: UUID, body: WorkOrderPatch, sb: Supabase = Depends(db)):
    current = await _get(sb, work_order_id)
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
