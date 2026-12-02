"""Runs one AI task: the engine sees plain data only, its output must pass the schema, and the only write is the
ai_tasks row (user JWT). A task never changes a work order, a price, an agreement or a customer-visible record."""
import logging
from uuid import UUID

from app.core.auth import AuthUser
from app.core.errors import NOT_FOUND, AppError
from app.models.ai import AiStatus, AiTask
from app.models.records import Status
from app.schemas.ai import DATA, Envelope
from app.services.ai_voice import Ask
from app.services.summary import CENT, load_rows, summarize
from app.services.supabase import Supabase, eq

log = logging.getLogger("app")
ASK = "אין מספיק מידע. נסו לפרט"


async def run_task(request, sb: Supabase, user: AuthUser, task: AiTask, work_order_id: UUID | None, input_ref: str, data: dict,
                   enrich=None) -> dict:
    """`enrich` (voice tasks): async, takes the engine's data and returns the final data, reading with the user's own JWT; it may raise
    Ask. It runs before the schema, so whatever it adds is validated like the engine's own output."""
    st = request.app.state
    status, result, confidence = AiStatus.failed, None, None  # invalid output is a failure, never stored as a result
    try:
        env = Envelope.model_validate(await st.engine.run(task.value, data))
        confidence = round(env.confidence, 3)
        if env.confidence < st.settings.ai_min_confidence:  # no guess: ask, and keep none of the proposed data
            status, result = AiStatus.needs_clarification, {"engine": env.engine, "question": env.question or ASK, "data": None}
        else:
            try:
                out = DATA[task].model_validate(await enrich(env.data) if enrich else env.data)
                status, result = AiStatus.completed, {"engine": env.engine, "question": None, "data": out.model_dump(mode="json")}
            except Ask as a:
                status, result = AiStatus.needs_clarification, {"engine": env.engine, "question": str(a), "data": None}
    except Exception as e:  # includes ValidationError
        log.warning("ai task %s failed: %s", task.value, type(e).__name__)
        confidence = None
    return await sb.insert("ai_tasks", {
        "owner_id": str(user.id), "work_order_id": str(work_order_id) if work_order_id else None, "task_type": task.value,
        "input_reference": input_ref, "result": result, "confidence": confidence, "status": status.value})


async def _one(sb: Supabase, table: str, params: dict) -> dict:
    rows = await sb.select(table, params)
    if not rows:
        raise NOT_FOUND
    return rows[0]


async def analyze_data(sb: Supabase, wo_id: UUID) -> dict:
    events = await sb.select("work_events", {"work_order_id": eq(wo_id), "order": "created_at.desc,id.desc", "limit": "100"})  # bounded input
    approved = await sb.select("work_agreements", {"work_order_id": eq(wo_id), "status": eq(Status.approved), "limit": "1"})
    return {"events": [{"event_type": e["event_type"], "description": e["description"][:500]} for e in reversed(events)],
            "has_approved_agreement": bool(approved)}


async def permission_data(sb: Supabase, wo_id: UUID, change_id: UUID, permission_id: UUID | None) -> dict:
    change = await _one(sb, "change_requests", {"id": eq(change_id), "work_order_id": eq(wo_id)})
    _, changes, perms = await load_rows(sb, wo_id)
    left = {p["permission_id"]: p["remaining"] for p in summarize(None, changes, perms)["permissions"]}
    items = [{"id": p["id"], "scope": p["permitted_scope"], "remaining": str(left[p["id"]])} for p in perms
             if permission_id is None or p["id"] == str(permission_id)]
    if permission_id and not items:
        raise AppError(422, "invalid_reference", "ההרשאה אינה מאושרת או אינה שייכת לעבודה זו")
    return {"change": {"description": change["description"], "amount": str(change["additional_amount"])}, "permissions": items}


async def draft_data(sb: Supabase, wo: dict, kind: str, notes: str | None) -> dict:
    customer = await _one(sb, "customers", {"id": eq(UUID(wo["customer_id"]))})
    agreement, changes, perms = await load_rows(sb, UUID(wo["id"]))
    agreed = summarize(agreement, changes, perms)["agreed_total"]
    return {"kind": kind, "notes": notes, "title": wo["title"], "customer_name": customer["full_name"], "agreed_total": str(agreed.quantize(CENT)),
            "changes": [{"description": c["description"], "amount": str(c["additional_amount"])} for c in changes
                        if c["status"] in (Status.approved, Status.pre_approved)]}


async def set_status(sb: Supabase, task_id: UUID, allowed: set[AiStatus], to: AiStatus) -> dict:
    """The professional's decision on a task; conditional on the status we read. Nothing else changes."""
    row = await _one(sb, "ai_tasks", {"id": eq(task_id)})  # own tasks only (RLS)
    if row["status"] not in allowed:
        raise AppError(409, "invalid_state", "הפעולה אינה אפשרית במצב הנוכחי של המשימה")
    rows = await sb.update("ai_tasks", {"id": eq(task_id), "status": eq(AiStatus(row["status"]))}, {"status": to.value})
    if not rows:
        raise AppError(409, "status_changed", "מצב המשימה השתנה. רעננו ונסו שוב")
    return rows[0]
