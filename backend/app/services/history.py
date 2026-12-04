"""A customer's jobs, newest first, with each job's figures from the one bill builder (so every total equals the engine's).
Reads: the jobs, then the bill rows of ALL jobs in the period, in id batches: the query count depends on the batch count, not on the jobs."""
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from app.core.errors import AppError
from app.models.records import AppointmentKind, AppointmentStatus, EventType, Status
from app.services import ics
from app.services.bill import BILLED, build, money
from app.services.summary import d
from app.services.supabase import Supabase, any_ids, any_of, eq

MAX_JOBS = 2000
BATCH = 100  # ids per request: keeps the URL short


def when(w: dict) -> datetime:
    """The date a job is filed under: completed, else opened, else created."""
    return ics.ts(w["completed_at"] or w["opened_at"] or w["created_at"])


async def history(sb: Supabase, customer_id: UUID, start: datetime | None, end: datetime | None, limit: int, offset: int) -> dict:
    """Period = [start, end): inclusive start, exclusive end, either may be open. Totals cover the whole period, the list is one page."""
    wos: list[dict] = []
    while len(wos) <= MAX_JOBS and (page := await sb.select("work_orders", {"customer_id": eq(customer_id), "order": "created_at.desc,id.desc",
                                                                        "limit": "1000", "offset": str(len(wos))})):
        wos += page  # newest first by created_at; the period is applied below, so this bound is on the customer's jobs
    if len(wos) > MAX_JOBS:
        raise AppError(422, "range_too_large", "יש ללקוח יותר מדי עבודות לעיבוד בבת אחת. בחרו תקופה צרה יותר או פנו לתמיכה")
    wos = sorted((w for w in wos if (start is None or when(w) >= start) and (end is None or when(w) < end)), key=lambda w: (when(w), w["id"]), reverse=True)
    rows: dict[str, dict[str, list]] = {w["id"]: {"a": [], "c": [], "p": [], "e": []} for w in wos}
    ids = [UUID(w["id"]) for w in wos]
    for i in range(0, len(ids), BATCH):
        s = {"work_order_id": any_ids(ids[i:i + BATCH]), "order": "created_at.asc,id.asc"}
        for key, table, extra in (("a", "work_agreements", {"status": eq(Status.approved)}), ("c", "change_requests", {"status": any_of(BILLED)}),
                                  ("p", "appointments", {"kind": eq(AppointmentKind.diagnosis), "status": eq(AppointmentStatus.confirmed)}),
                                  ("e", "work_events", {"event_type": eq(EventType.completion_summary)})):
            for r in await sb.select_all(table, {**s, **extra}):
                rows[r["work_order_id"]][key].append(r)
    jobs, fees, agreed = [], Decimal(0), Decimal(0)
    for w in wos:
        r = rows[w["id"]]
        b = build(r["a"][:1], r["c"], r["p"], r["e"])
        agreed += d(b["total"])
        fees += d(b["visit_fee"]["amount"]) if b["visit_fee"] else 0
        jobs.append({"work_order_id": w["id"], "title": w["title"], "status": w["status"], "opened_at": w["opened_at"], "completed_at": w["completed_at"],
                     "agreed_total": b["total"], "visit_fee": b["visit_fee"] and b["visit_fee"]["amount"],
                     "summary_text": (b["summary_text"] or "").strip().split("\n")[0][:200] or None,
                     "changes_count": sum(c["basis"] in ("approved", "within_overrun") for c in b["changes"])})
    return {"items": jobs[offset:offset + limit], "limit": limit, "offset": offset,
            "totals": {"jobs": len(jobs), "agreed_total_sum": money(agreed), "visit_fees_sum": money(fees)}}
