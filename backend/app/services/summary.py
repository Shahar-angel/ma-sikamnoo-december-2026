"""The one place that adds up money: the work order summary and the portal's agreed total both use it."""
from decimal import Decimal
from uuid import UUID

from app.models.records import Status
from app.services.supabase import NOT_NULL, Supabase, any_of, eq

CENT = Decimal("0.01")


def d(v) -> Decimal:
    return Decimal(str(v))


def summarize(agreement: dict | None, changes: list[dict], permissions: list[dict]) -> dict:
    """agreed = approved agreement + approved and pre-approved changes; pending = changes awaiting the customer."""
    total = lambda rows: sum((d(c["additional_amount"]) for c in rows), Decimal(0))
    agreed = (d(agreement["total_amount"]) if agreement else Decimal(0)) + total(
        [c for c in changes if c["status"] in ("approved", "pre_approved")])
    perms = []
    linked = {p["id"] for p in permissions if p.get("agreement_id")}  # every agreement-linked one, revoked too: usage is cumulative
    for p in permissions:
        if p["status"] == "approved":
            ids = linked if p.get("agreement_id") else {p["id"]}
            used = total([c for c in changes if c["status"] == "pre_approved" and c.get("covered_by_permission_id") in ids])
            perms.append({"permission_id": p["id"], "maximum": d(p["maximum_amount"]), "used": used,
                          "remaining": max(Decimal(0), d(p["maximum_amount"]) - used)})
    return {"agreed_total": agreed, "pending_total": total([c for c in changes if c["status"] == "pending"]), "permissions": perms}


async def load_rows(sb: Supabase, work_order_id: UUID) -> tuple[dict | None, list[dict], list[dict]]:
    """The rows `summarize` needs: only the counted statuses, paged until exhausted (a partial total fails closed, 503)."""
    scope = {"work_order_id": eq(work_order_id), "order": "created_at.asc,id.asc"}
    agreements = await sb.select("work_agreements", {**scope, "status": eq(Status.approved), "limit": "1"})
    changes = await sb.select_all("change_requests", {**scope, "status": any_of({Status.approved, Status.pre_approved, Status.pending})})
    permissions = await sb.select_all("permissions", {**scope, "status": eq(Status.approved)})
    linked = await sb.select_all("permissions", {**scope, "agreement_id": NOT_NULL})  # also revoked: they carry usage
    permissions += [p for p in linked if p["status"] != Status.approved]
    return (agreements[0] if agreements else None), changes, permissions
