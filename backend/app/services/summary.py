"""The one place that adds up money: the work order summary and the portal's agreed total both use it."""
from decimal import Decimal

CENT = Decimal("0.01")


def d(v) -> Decimal:
    return Decimal(str(v))


def summarize(agreement: dict | None, changes: list[dict], permissions: list[dict]) -> dict:
    """agreed = approved agreement + approved and pre-approved changes; pending = changes awaiting the customer."""
    total = lambda rows: sum((d(c["additional_amount"]) for c in rows), Decimal(0))
    agreed = (d(agreement["total_amount"]) if agreement else Decimal(0)) + total(
        [c for c in changes if c["status"] in ("approved", "pre_approved")])
    perms = []
    for p in permissions:
        if p["status"] == "approved":
            used = total([c for c in changes if c["status"] == "pre_approved" and c.get("covered_by_permission_id") == p["id"]])
            perms.append({"permission_id": p["id"], "maximum": d(p["maximum_amount"]), "used": used,
                          "remaining": d(p["maximum_amount"]) - used})
    return {"agreed_total": agreed, "pending_total": total([c for c in changes if c["status"] == "pending"]), "permissions": perms}
