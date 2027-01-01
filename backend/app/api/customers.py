import re
import unicodedata
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request

from app.api.ai import field_text_limit
from app.api.deps import db, page
from app.core.auth import AuthUser, current_user
from app.core.errors import NOT_FOUND, AppError
from app.models.records import AppointmentStatus, Status
from app.models.work_order import WorkOrderStatus
from app.schemas.customer import ActiveWork, CustomerHit, CustomerIn, CustomerListOut, CustomerOut, CustomerPatch
from app.services import audit, ics, missing, nextstep
from app.services.ai_voice import find_rows
from app.services.history import history
from app.services.messaging import normalize_phone
from app.services.bill import money
from app.services.summary import load_rows, summarize
from app.services.wrap import profile_flags
from app.services.supabase import IS_NULL, Supabase, any_ids, any_of, eq, gte, lt

router = APIRouter(prefix="/customers", tags=["customers"])


async def search(sb: Supabase, q: str) -> list[CustomerHit]:
    """The text goes to the database function as one bound argument; it builds its own escaped pattern under RLS."""
    bad = any(unicodedata.category(ch) == "Cc" for ch in q)  # checked before trimming, so a trailing newline is refused too
    q = q.strip()
    if bad or not 2 <= len(q) <= 60:
        raise AppError(422, "validation_error", "הנתונים שנשלחו אינם תקינים")
    rows = await find_rows(sb, q, 10)
    hits = [CustomerHit(id=r["id"], full_name=r["full_name"], phone=r["phone"], address=r["address"],
                        active_work_order=None if r["wo_id"] is None else {"id": r["wo_id"], "title": r["wo_title"], "status": r["wo_status"]})
            for r in rows]
    await add_visits(sb, hits)
    return hits


async def add_visits(sb: Supabase, items: list) -> None:
    """Sets active_work_order.next_visit_at on each item (own rows, RLS): the earliest future visit that is waiting or confirmed."""
    jobs = {i.active_work_order.id: i.active_work_order for i in items if i.active_work_order}
    if not jobs:
        return
    now = datetime.now(timezone.utc)
    rows = await sb.select("appointments", {"work_order_id": any_ids(set(jobs)), "status": any_of({AppointmentStatus.proposed, AppointmentStatus.confirmed}),
                                            "and": f"(starts_at.{gte(now)},starts_at.{lt(now + timedelta(days=730))})", "order": "starts_at.asc,id.asc", "limit": "500"})
    for r in reversed(rows):  # the earliest wins
        jobs[UUID(r["work_order_id"])].next_visit_at = datetime.fromisoformat(r["starts_at"].replace("Z", "+00:00"))


@router.get("", dependencies=[Depends(field_text_limit)])  # search runs up to ~11 queries: same per-user cap as field-text
async def list_customers(p: dict = Depends(page), q: str | None = Query(None, max_length=500), sb: Supabase = Depends(db)):
    if q is not None:
        return {"items": await search(sb, q), "limit": 10, "offset": 0}
    rows = await sb.select("customers", {**p, "order": "created_at.desc,id.desc"})
    items = [CustomerListOut.model_validate(r) for r in rows]
    if items:  # the newest job that is not closed (as the card does), so the list can say "אין מועד"
        jobs = await sb.select("work_orders", {"customer_id": any_ids({i.id for i in items}), "status": any_of(set(WorkOrderStatus) - {WorkOrderStatus.closed}),
                                               "order": "created_at.desc,id.desc", "limit": "500"})
        for i in items:
            j = next((j for j in jobs if j["customer_id"] == str(i.id)), None)
            i.active_work_order = None if j is None else ActiveWork(id=j["id"], title=j["title"], status=j["status"])
        await add_visits(sb, items)
    return {"items": items, "limit": int(p["limit"]), "offset": int(p["offset"])}


@router.post("", response_model=CustomerOut, status_code=201)
async def create_customer(body: CustomerIn, user: AuthUser = Depends(current_user), sb: Supabase = Depends(db)):
    return await sb.insert("customers", {**body.model_dump(), "owner_id": str(user.id)})  # owner always from the JWT


@router.get("/board")
async def customers_board(sb: Supabase = Depends(db)):
    """Every customer with the group, the one status line and the next step (services/nextstep), most urgent first."""
    # shortcut: 500 newest customers and one page of rows per table; page in the database when a professional outgrows it
    people = await sb.select("customers", {"order": "created_at.desc,id.desc", "limit": "500"})
    jobs = await sb.select("work_orders", {"order": "created_at.desc,id.desc", "limit": "1000"})
    newest, titles = {}, {}
    for j in jobs:
        titles.setdefault(j["customer_id"], []).append(j["title"])  # every job's title: the screen's search finds by it
        if j["status"] != WorkOrderStatus.closed:
            newest.setdefault(j["customer_id"], j)
    active = {j["id"] for j in newest.values() if j["status"] != "completed"}
    rows = {}
    for table in ("appointments", "work_agreements", "change_requests", "permissions"):
        rows[table] = {}
        if active:
            for r in await sb.select(table, {"work_order_id": any_ids({UUID(i) for i in active}), "order": "created_at.asc,id.asc", "limit": "1000"}):
                rows[table].setdefault(r["work_order_id"], []).append(r)
    events = {}
    if active:  # "nothing was recorded after the visit" needs the job's log, newest first
        for r in await sb.select("work_events", {"work_order_id": any_ids({UUID(i) for i in active}), "order": "created_at.desc,id.desc", "limit": "1000"}):
            events.setdefault(r["work_order_id"], []).append(r)
    profile = await sb.select("profiles", {})
    diag = not profile or profile[0].get("diagnosis_enabled") is not False
    now, items = datetime.now(timezone.utc), []
    for c in people:
        job = newest.get(c["id"])
        of = lambda table: rows[table].get(job["id"], []) if job else []
        st = nextstep.customer_status(c["id"], job, of("appointments"), of("work_agreements"), of("change_requests"), of("permissions"), diag, now,
                                      events.get(job["id"], []) if job else [])
        items.append({"id": c["id"], "full_name": c["full_name"], "phone": c["phone"], "address": c["address"], "title": job["title"] if job else None, "titles": titles.get(c["id"], []), **st})

    def order(i):  # finished jobs newest first; everything else: rank, then the oldest wait or the nearest visit
        t = datetime.fromisoformat(i["at"]).timestamp()
        return (i["rank"], -t if i["group"] == "done" else t, i["full_name"])

    items.sort(key=order)
    approved, waiting = Decimal(0), Decimal(0)  # the money of the open jobs, for the one line on home and on the board
    for wo in active:
        ags, changes = rows["work_agreements"].get(wo, []), rows["change_requests"].get(wo, [])
        sm = summarize(next((a for a in ags if a["status"] == Status.approved), None), changes, [])
        approved += sm["agreed_total"]
        waiting += sm["pending_total"] + sum((Decimal(str(a["total_amount"])) for a in ags if a["status"] == Status.pending), Decimal(0))
    return {"money": {"approved": money(approved), "waiting": money(waiting)}, "groups": [{"key": k, "label": v} for k, v in nextstep.GROUPS.items()], "items": [{k: v for k, v in i.items() if k not in ("rank", "at")} for i in items]}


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
    out = {"customer": {k: cust[0][k] for k in ("full_name", "phone", "email", "address")}, "current_work": None,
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
    agr, chg, perms = await load_rows(sb, wo_id)
    sm = summarize(agr, chg, perms)
    out["current_work"] = {
        "id": cur["id"], "title": cur["title"], "status": cur["status"], "pending": pending,
        "next_appointment": None if nxt is None else {k: nxt[k] for k in ("id", "starts_at", "kind", "status")},
        "missing": await missing.of_job(sb, cur, (await profile_flags(sb))["diagnosis_enabled"]),
        "agreed_total": money(sm["agreed_total"]), "pending_total": money(sm["pending_total"]),
        "additions": [{"description": c["description"], "amount": money(c["additional_amount"]), "status": c["status"]} for c in chg if c["status"] in (Status.approved, Status.pre_approved, Status.pending)],
    }
    return out


@router.get("/{customer_id}/history")
async def customer_history(customer_id: UUID, request: Request, start: datetime | None = Query(None, alias="from"), end: datetime | None = Query(None, alias="to"),
                           limit: int = Query(20, ge=1, le=50), offset: int = Query(0, ge=0, le=100_000),
                           user: AuthUser = Depends(current_user), sb: Supabase = Depends(db)):
    """The customer's jobs, newest first (by completed, else opened, else created date). Period: from inclusive, to exclusive, both timezone-aware,
    from < to, at most 10 years. Amounts are the engine's; viewing them is written to the audit log (ids and dates only)."""
    for v in (start, end):
        if v is not None and v.tzinfo is None:
            raise AppError(422, "validation_error", "התאריכים חייבים לכלול אזור זמן")
    try:
        bad = bool(start and end and not (start < end and end - start <= timedelta(days=3660)))  # a subtraction: no overflow near year 9999
        bad = bad or any(v.astimezone(timezone.utc).year < 1900 for v in (start, end) if v)  # the conversion to UTC can overflow near year 1
    except OverflowError:
        bad = True
    if bad:
        raise AppError(422, "validation_error", "הטווח חייב להיות מההתחלה אל הסוף, עד עשר שנים")
    cust = await sb.select("customers", {"id": eq(customer_id)})
    if not cust:
        raise NOT_FOUND
    out = {"customer": {k: cust[0][k] for k in ("full_name", "phone", "email", "address")}, **await history(sb, customer_id, start, end, limit, offset)}
    # audit.record never raises (project convention): if its write fails, the view is returned and the failure is logged without details
    await audit.record(request.app.state.sb, user.id, None, "professional", "customer_history_viewed",
                       {"customer_id": str(customer_id), "from": start and start.isoformat(), "to": end and end.isoformat()})
    return out


def _number(phone: str | None) -> str:
    return normalize_phone(phone) or re.sub(r"[ \-().]", "", phone or "")


@router.patch("/{customer_id}", response_model=CustomerOut)
async def patch_customer(customer_id: UUID, body: CustomerPatch, request: Request, user: AuthUser = Depends(current_user), sb: Supabase = Depends(db)):
    before = await sb.select("customers", {"id": eq(customer_id)})
    changes = body.changes()
    if before and "phone" in changes and _number(before[0]["phone"]) == _number(changes["phone"]):
        del changes["phone"]  # the same number written another way: the database would end every link
    rows = await sb.update("customers", {"id": eq(customer_id)}, changes) if changes else before
    if not rows:
        raise NOT_FOUND
    if before and before[0]["phone"] != rows[0]["phone"]:  # the old number may belong to someone else now: its links stop
        # the links were revoked by the database in the same write (phone_revokes_links): here only the record of it
        await audit.record(request.app.state.sb, user.id, None, "professional", "portal_link_revoked", {"customer_id": str(customer_id)})
    return rows[0]
