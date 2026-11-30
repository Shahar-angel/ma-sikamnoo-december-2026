"""AI routes. They write ai_tasks only (user JWT). Confirm and dismiss mark the task; neither creates or changes anything else."""
from uuid import UUID

from fastapi import APIRouter, Depends, Request

from app.api.deps import db, get_work_order
from app.core.auth import AuthUser, current_user
from app.core.errors import AppError
from app.models.ai import AiStatus, AiTask
from app.schemas.ai import CheckPermissionIn, DraftIn, ProposeIn, TaskOut
from app.services import audit, ai
from app.services.supabase import Supabase, eq

router = APIRouter(tags=["ai"])
WO = "/work-orders/{work_order_id}/ai"


@router.post("/ai/propose-work-order", response_model=TaskOut, status_code=201)
async def propose(body: ProposeIn, request: Request, user: AuthUser = Depends(current_user), sb: Supabase = Depends(db)):
    # the text itself is never stored as an input; only its length is referenced
    return await ai.run_task(request, sb, user, AiTask.propose_work_order, None, f"text:{len(body.text)}", {"text": body.text})


@router.post(WO + "/analyze", response_model=TaskOut, status_code=201)
async def analyze(work_order_id: UUID, request: Request, user: AuthUser = Depends(current_user), sb: Supabase = Depends(db)):
    await get_work_order(sb, work_order_id)
    return await ai.run_task(request, sb, user, AiTask.analyze, work_order_id, "events", await ai.analyze_data(sb, work_order_id))


@router.post(WO + "/check-permission", response_model=TaskOut, status_code=201)
async def check_permission(work_order_id: UUID, body: CheckPermissionIn, request: Request, user: AuthUser = Depends(current_user),
                           sb: Supabase = Depends(db)):
    await get_work_order(sb, work_order_id)
    data = await ai.permission_data(sb, work_order_id, body.change_id, body.permission_id)
    return await ai.run_task(request, sb, user, AiTask.check_permission, work_order_id, f"change:{body.change_id}", data)


@router.post(WO + "/draft", response_model=TaskOut, status_code=201)
async def draft(work_order_id: UUID, body: DraftIn, request: Request, user: AuthUser = Depends(current_user), sb: Supabase = Depends(db)):
    wo = await get_work_order(sb, work_order_id)
    return await ai.run_task(request, sb, user, AiTask(body.kind), work_order_id, body.kind,
                             await ai.draft_data(sb, wo, body.kind, body.notes))


@router.post("/attachments/{attachment_id}/transcribe", response_model=TaskOut, status_code=201)
async def transcribe(attachment_id: UUID, request: Request, user: AuthUser = Depends(current_user), sb: Supabase = Depends(db)):
    rows = await sb.select("attachments", {"id": eq(attachment_id)})  # own (RLS), else 404
    if not rows:
        raise AppError(404, "not_found", "הפריט לא נמצא")
    if not rows[0]["file_type"].startswith("audio/"):
        raise AppError(422, "not_audio", "אפשר לתמלל רק הקלטה")
    return await ai.run_task(request, sb, user, AiTask.transcribe, UUID(rows[0]["work_order_id"]), f"attachment:{attachment_id}",
                             {"file_type": rows[0]["file_type"]})


@router.post("/ai/tasks/{task_id}/confirm", response_model=TaskOut)
async def confirm(task_id: UUID, request: Request, user: AuthUser = Depends(current_user), sb: Supabase = Depends(db)):
    row = await ai.set_status(sb, task_id, {AiStatus.completed}, AiStatus.confirmed)
    if row["work_order_id"]:
        await audit.record(request.app.state.sb, user.id, row["work_order_id"], "professional", "ai_task_confirmed", {"task": row["task_type"]})
    out = TaskOut.model_validate(row)
    if row["task_type"] == AiTask.propose_work_order:  # data for the normal create route; nothing is created here
        d = row["result"]["data"]
        out.prefill = {k: d[k]["value"] for k in ("title", "description", "address", "customer_name", "customer_phone")}
    return out


@router.post("/ai/tasks/{task_id}/dismiss", response_model=TaskOut)
async def dismiss(task_id: UUID, sb: Supabase = Depends(db)):
    return await ai.set_status(sb, task_id, {AiStatus.completed, AiStatus.needs_clarification, AiStatus.failed}, AiStatus.dismissed)
