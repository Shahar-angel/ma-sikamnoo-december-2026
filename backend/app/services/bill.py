"""The itemised bill, built on the server only. One builder for the professional (RLS) and the portal (token scope):
both pass rows already limited to what they may see, so the same figures reach both."""
from decimal import Decimal
from uuid import UUID

from app.models.records import AppointmentKind, AppointmentStatus, EventType, Status
from app.services import ics
from app.services.summary import CENT, d, summarize
from app.services.supabase import Supabase, any_of, eq

BASIS = {Status.pre_approved: "within_overrun", Status.approved: "approved", Status.rejected: "rejected", Status.pending: "pending"}
BILLED = set(BASIS)  # the change statuses a bill lists; drafts and cancelled ones are not


def money(v) -> str:
    return str(d(v).quantize(CENT))


def opt(v) -> str | None:
    return None if v is None else money(v)


def change_row(c: dict) -> dict:
    """One addition: its own lines (net, before VAT), its VAT and its gross, marked with its status. Never the original estimate's data."""
    if c.get("items") is not None:
        lines = [{"kind": i["kind"], "description": i["description"], "amount": opt(i["amount"])} for i in c["items"]]
    else:
        lines = [{"kind": "other", "description": c["description"], "amount": money(c["subtotal"] if c.get("subtotal") is not None else c["additional_amount"])}]
    return {"description": c["description"], "amount": money(c["additional_amount"]), "basis": BASIS[c["status"]], "lines": lines,
            "vat_rate": opt(c.get("vat_rate")) if c.get("add_vat") else None, "vat_amount": opt(c.get("vat_amount")) if c.get("add_vat") else None,
            "decided_at": None if c["status"] == Status.pending else c["updated_at"]}


def fee_row(a: dict) -> dict:
    """The paid diagnosis visit as its own small bill: net, VAT and total (never added to the job's total). The VAT is read from the row's own
    figures (fee_total minus net), so a fee whose VAT flag was lost on the way in is still shown with what the database charged."""
    net = d(a["net_amount"]) if a.get("net_amount") is not None else d(a["fee_total"])
    vat = d(a["fee_total"]) - net
    return {"amount": money(a["fee_total"]), "net": money(net), "vat_rate": opt(a.get("vat_rate")) if vat else None, "vat_amount": money(vat) if vat else None,
            "vat_included": bool(vat), "note": "separate"}


def build(agreements: list[dict], changes: list[dict], appointments: list[dict], events: list[dict]) -> dict:
    agr = next((a for a in agreements if a["status"] == Status.approved), None)
    changes = [c for c in changes if c["status"] in BILLED]
    sm = summarize(agr, changes, [])
    lines, vat = [], None
    if agr:
        if agr.get("items") is not None:
            lines = [{"kind": i["kind"], "description": i["description"], "amount": opt(i["amount"])} for i in agr["items"]]
        else:  # legacy or net-only: one line (legacy rows carry subtotal = total and no VAT)
            lines = [{"kind": "other", "description": agr["terms"], "amount": money(agr["subtotal"] if agr.get("subtotal") is not None else agr["total_amount"])}]
        if agr.get("add_vat"):
            vat = {"rate": money(agr["vat_rate"]), "amount": money(agr["vat_amount"])}
    by_rate: dict[str, object] = {}  # VAT per rate: the estimate and every addition can carry a different rate (a rate that changed between them)
    for r in ([agr] if agr and agr.get("add_vat") else []) + [c for c in changes if c["status"] != Status.rejected and c.get("add_vat")]:
        if d(r.get("vat_amount") or 0):
            by_rate[money(r["vat_rate"])] = by_rate.get(money(r["vat_rate"]), 0) + d(r["vat_amount"])
    fees = [a for a in appointments if a["kind"] == AppointmentKind.diagnosis and a["status"] == AppointmentStatus.confirmed and a.get("fee_total") is not None]
    fee = max(fees, key=lambda a: (ics.ts(a["starts_at"]), a["id"]), default=None)
    done = max((e for e in events if e["event_type"] == EventType.completion_summary), key=lambda e: (e["created_at"], e["id"]), default=None)
    return {
        "lines": lines, "vat": vat, "estimate_total": opt(agr["total_amount"]) if agr else None,
        "changes": [change_row(c) for c in changes],
        "total": money(sm["agreed_total"]),  # the same function as the work order summary: what is approved
        "pending_total": money(sm["pending_total"]),  # additions waiting for the customer
        "grand_total": money(sm["agreed_total"] + sm["pending_total"]),  # approved + pending: the one updated figure, never counted twice
        "vat_total": money((d(agr["vat_amount"]) if agr and agr.get("add_vat") else 0) + sum((d(c.get("vat_amount") or 0) for c in changes if c["status"] != Status.rejected), 0)),
        "vat_by_rate": [{"rate": r, "amount": money(by_rate[r])} for r in sorted(by_rate, key=Decimal)],
        "visit_fee": None if fee is None else fee_row(fee),
        "summary_text": done["description"] if done else None,
        "partial": bool(agr and agr.get("has_unknown")),
    }


async def load(sb: Supabase, work_order_id: UUID) -> dict:
    """The professional's bill: only the columns and statuses it needs, paged until exhausted."""
    s = {"work_order_id": eq(work_order_id), "order": "created_at.asc,id.asc"}
    agreements = await sb.select("work_agreements", {**s, "status": eq(Status.approved), "limit": "1"})
    changes = await sb.select_all("change_requests", {**s, "status": any_of(BILLED)})
    appts = await sb.select_all("appointments", {**s, "kind": eq(AppointmentKind.diagnosis), "status": eq(AppointmentStatus.confirmed)})
    events = await sb.select("work_events", {"work_order_id": eq(work_order_id), "event_type": eq(EventType.completion_summary),
                                             "order": "created_at.desc,id.desc", "limit": "1"})
    return build(agreements, changes, appts, events)
