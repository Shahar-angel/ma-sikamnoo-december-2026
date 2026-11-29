from fastapi import Depends, Query, Request

from app.core.auth import AuthUser, current_user
from app.services.supabase import Supabase


def db(request: Request, user: AuthUser = Depends(current_user)) -> Supabase:
    return request.app.state.sb.for_user(user.token)


def page(limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0, le=100_000)) -> dict:
    return {"limit": str(limit), "offset": str(offset)}
