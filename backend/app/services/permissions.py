"""Pre-approval: the professional's confirmation is checked with their own JWT, then the database decides the cap."""
from uuid import UUID

from app.core.errors import NOT_FOUND, AppError
from app.models.records import Status
from app.services import audit
from app.services.supabase import Supabase, SupabaseFactory, eq


async def apply_preapproved(factory: SupabaseFactory, user_sb: Supabase, owner_id: UUID, change_id: UUID,
                            permission_id: UUID, version: int) -> bool:
    # both rows must be visible to this user (RLS), so they are theirs, and must belong to one work order
    changes = await user_sb.select("change_requests", {"id": eq(change_id)})
    perms = await user_sb.select("permissions", {"id": eq(permission_id)})
    if not changes or not perms:
        raise NOT_FOUND
    c, p = changes[0], perms[0]
    if c["work_order_id"] != p["work_order_id"]:
        raise AppError(422, "invalid_reference", "ההרשאה והשינוי אינם שייכים לאותה עבודה")
    if c["status"] not in (Status.draft, Status.pending) or c["version"] != version:
        raise AppError(409, "stale_version", "הבקשה השתנתה. רעננו ונסו שוב")
    applied = await factory.service().rpc("apply_preapproved_change", {
        "p_change_id": str(change_id), "p_permission_id": str(permission_id), "p_version": version})
    await audit.record(factory, owner_id, c["work_order_id"], "professional",
                       "permission_applied" if applied else "permission_refused",
                       {"change_id": str(change_id), "permission_id": str(permission_id)})
    return applied
