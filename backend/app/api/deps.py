from uuid import UUID

from fastapi import Depends, Query, Request

from app.core.auth import AuthUser, current_user
from app.core.errors import NOT_FOUND
from app.services.supabase import Supabase, eq


def db(request: Request, user: AuthUser = Depends(current_user)) -> Supabase:
    return request.app.state.sb.for_user(user.token)


def page(limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0, le=100_000)) -> dict:
    return {"limit": str(limit), "offset": str(offset)}


async def get_work_order(sb: Supabase, work_order_id: UUID) -> dict:
    """The user's own work order (RLS), else 404 for missing and foreign alike."""
    rows = await sb.select("work_orders", {"id": eq(work_order_id)})
    if not rows:
        raise NOT_FOUND
    return rows[0]
