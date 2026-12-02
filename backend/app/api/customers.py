import unicodedata
from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, Query

from app.api.deps import db, page
from app.core.auth import AuthUser, current_user
from app.core.errors import NOT_FOUND, AppError
from app.models.records import AppointmentStatus, Status
from app.models.work_order import WorkOrderStatus
from app.schemas.customer import CustomerHit, CustomerIn, CustomerOut, CustomerPatch
from app.services import ics
from app.services.bill import money
from app.services.summary import load_rows, summarize
from app.services.supabase import IS_NULL, Supabase, any_of, eq

router = APIRouter(prefix="/customers", tags=["customers"])


async def search(sb: Supabase, q: str) -> list[CustomerHit]:
    """The text goes to the database function as one bound argument; it builds its own escaped pattern under RLS."""
    bad = any(unicodedata.category(ch) == "Cc" for ch in q)  # checked before trimming, so a trailing newline is refused too
    q = q.strip()
    if bad or not 2 <= len(q) <= 60:
        raise AppError(422, "validation_error", "הנתונים שנשלחו אינם תקינים")
    rows = await sb.rpc_rows("search_customers", {"p_q": q})
    return [CustomerHit(id=r["id"], full_name=r["full_name"], phone=r["phone"], address=r["address"],
                        active_work_order=None if r["wo_id"] is None else {"id": r["wo_id"], "title": r["wo_title"], "status": r["wo_status"]})
            for r in rows]


@router.get("")
async def list_customers(p: dict = Depends(page), q: str | None = Query(None, max_length=500), sb: Supabase = Depends(db)):
    if q is not None:
        return {"items": await search(sb, q), "limit": 10, "offset": 0}
    rows = await sb.select("customers", {**p, "order": "created_at.desc,id.desc"})
    return {"items": [CustomerOut.model_validate(r) for r in rows], "limit": int(p["limit"]), "offset": int(p["offset"])}


@router.post("", response_model=CustomerOut, status_code=201)
async def create_customer(body: CustomerIn, user: AuthUser = Depends(current_user), sb: Supabase = Depends(db)):
    return await sb.insert("customers", {**body.model_dump(), "owner_id": str(user.id)})  # owner always from the JWT


@router.get("/{customer_id}", response_model=CustomerOut)
async def get_customer(customer_id: UUID, sb: Supabase = Depends(db)):
    rows = await sb.select("customers", {"id": eq(customer_id)})
    if not rows:
        raise NOT_FOUND
    return rows[0]


@router.get("/{customer_id}/summary")
async def customer_summary(customer_id: UUID, sb: Supabase = Depends(db)):
    """The card: the current job (the newest one that is not closed) and how many came before. No amounts of earlier jobs."""
    cust = await sb.select("customers", {"id": eq(customer_id)})
    if not cust:
        raise NOT_FOUND
    jobs = await sb.select_all("work_orders", {"customer_id": eq(customer_id), "order": "created_at.desc,id.desc"})
    cur = next((j for j in jobs if j["status"] != WorkOrderStatus.closed), None)
    out = {"customer": {k: cust[0][k] for k in ("full_name", "phone", "address")}, "current_work": None,
           "previous_count": len(jobs) - (cur is not None)}
    if cur is None:
        return out
    wo_id = UUID(cur["id"])
    scope = {"work_order_id": eq(wo_id)}
    pending = []
    for table in ("work_agreements", "permissions", "change_requests"):
        if not pending and await sb.select(table, {**scope, "status": eq(Status.pending), "limit": "1"}):
            pending.append("awaiting_customer")
    appts = await sb.select_all("appointments", {**scope, "status": any_of({AppointmentStatus.proposed, AppointmentStatus.confirmed}),
                                                 "order": "starts_at.asc,id.asc"})
    future = [a for a in appts if ics.ts(a["starts_at"]) > datetime.now(timezone.utc)]
    if any(a["status"] == AppointmentStatus.proposed for a in future):
        pending.append("appointment_awaiting_answer")
    if await sb.select("customer_updates", {**scope, "seen_at": IS_NULL, "limit": "1"}):
        pending.append("unseen_update")
    nxt = future[0] if future else None
    out["current_work"] = {
        "id": cur["id"], "title": cur["title"], "status": cur["status"], "pending": pending,
        "next_appointment": None if nxt is None else {k: nxt[k] for k in ("starts_at", "kind", "status")},
        "agreed_total": money(summarize(*await load_rows(sb, wo_id))["agreed_total"]),
    }
    return out


@router.patch("/{customer_id}", response_model=CustomerOut)
async def patch_customer(customer_id: UUID, body: CustomerPatch, sb: Supabase = Depends(db)):
    rows = await sb.update("customers", {"id": eq(customer_id)}, body.changes())
    if not rows:
        raise NOT_FOUND
    return rows[0]
