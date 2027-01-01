"""The removal link of a reminder (no login). Only a POST changes anything: link previewers open links. The answer never says whose it is."""
from fastapi import APIRouter, Request
from pydantic import Field

from app.core.errors import AppError
from app.core.ratelimit import client_ip
from app.schemas.base import In
from app.services.reminders import stop_messages

router = APIRouter(tags=["unsubscribe"])


class StopIn(In):
    token: str = Field(pattern=r"^[A-Za-z0-9_-]{22}$")


@router.post("/unsubscribe")
async def unsubscribe(body: StopIn, request: Request):
    request.app.state.portal_limiter.hit("ip:" + client_ip(request))
    result = await stop_messages(request.app.state.sb, body.token)
    if result not in ("done", "already"):
        raise AppError(404, "not_found", "הקישור אינו תקין")
    return {"result": result}
