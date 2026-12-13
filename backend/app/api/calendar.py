"""Google Calendar connection of the professional (JWT). The frontend page that Google redirects to posts the code and the state
here with the user's own token: the state is bound to that user and works once. No route writes to the calendar: the scheduled
worker (run_calendar.py) does, from the queue the database keeps.
For the frontend page that receives Google's redirect: serve it with `Referrer-Policy: no-referrer`, read `code` and `state` from the
URL and remove them from it at once (history.replaceState), then post them here. They are one-time values, but must not linger in
history, logs or a Referer header."""
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from pydantic import Field, StrictStr

from app.api.deps import db
from app.core.auth import AuthUser, current_user
from app.core.errors import AppError
from app.core.exact import ExactRoute
from app.schemas.base import In
from app.services import audit, calendar_sync
from app.services.supabase import Supabase

router = APIRouter(prefix="/calendar/google", tags=["calendar"], route_class=ExactRoute)
OFF = AppError(503, "calendar_unavailable", "חיבור היומן אינו מוגדר כרגע")


class CallbackIn(In):
    code: Annotated[StrictStr, Field(pattern=r"^[A-Za-z0-9._~/\-]{1,512}$")]
    state: Annotated[StrictStr, Field(pattern=r"^[A-Za-z0-9_\-]{43}$")]


def _cal(request: Request, user: AuthUser) -> calendar_sync.Calendar:
    cal = request.app.state.calendar
    if cal is None:
        raise OFF
    request.app.state.user_limiter.hit(f"calendar:{user.id}")
    return cal


@router.post("/start")
async def start(request: Request, user: AuthUser = Depends(current_user)):
    cal = _cal(request, user)
    return {"auth_url": await calendar_sync.start(request.app.state.sb, cal, user.id)}


@router.post("/callback")
async def callback(body: CallbackIn, request: Request, user: AuthUser = Depends(current_user)):
    cal = _cal(request, user)
    await calendar_sync.connect(request.app.state.sb, cal, user.id, body.code, body.state)
    await audit.record(request.app.state.sb, user.id, None, "professional", "calendar_connected", {})
    return {"connected": True}


@router.get("")
async def status(request: Request, sb: Supabase = Depends(db)):
    """Always answers, so the screen can hide the button when the feature is off. The token column is not granted to the user."""
    configured = request.app.state.calendar is not None
    rows = await sb.select("calendar_connections", {"select": "status,connected_at,last_error"}) if configured else []
    row = rows[0] if rows else None
    return {"configured": configured, "connected": row is not None, "status": row["status"] if row else None,
            "connected_at": row["connected_at"] if row else None, "last_error": row["last_error"] if row else None}


@router.delete("")
async def disconnect(request: Request, user: AuthUser = Depends(current_user)):
    """Revokes the grant at Google when it can (revoked says whether it did) and always deletes the stored token and the waiting
    jobs here. Events already written stay in the user's Google calendar: nothing is deleted there."""
    request.app.state.user_limiter.hit(f"calendar:{user.id}")
    # works with the feature off too: the token is deleted here, and Google is asked to revoke only when it is configured
    revoked = await calendar_sync.disconnect(request.app.state.sb, request.app.state.calendar, user.id)
    await audit.record(request.app.state.sb, user.id, None, "professional", "calendar_disconnected", {"revoked": revoked})
    return {"disconnected": True, "revoked": revoked}
