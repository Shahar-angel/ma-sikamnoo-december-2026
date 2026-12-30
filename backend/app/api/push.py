"""Web Push for the professional: whether it is available, subscribe this browser, turn it off. Sending lives in services/push.py."""
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Request
from pydantic import field_validator

from app.api.deps import db
from app.core.auth import AuthUser, current_user
from app.core.errors import AppError
from app.schemas.base import In
from app.services import push
from app.services.supabase import Supabase, eq

router = APIRouter(prefix="/push", tags=["push"])


class SubscribeIn(In):
    endpoint: str
    p256dh: str
    auth: str

    @field_validator("endpoint")
    @classmethod
    def _endpoint(cls, v: str) -> str:
        if not 20 <= len(v) <= 500 or not push.known_host(v) or any(c.isspace() or ord(c) < 32 for c in v):
            raise ValueError("endpoint")
        return v

    @field_validator("p256dh")
    @classmethod
    def _p256dh(cls, v: str) -> str:
        try:
            raw = push.b64d(v)
        except ValueError:
            raise ValueError("key")
        if len(v) > 100 or len(raw) != 65 or raw[0] != 4:
            raise ValueError("key")
        return v

    @field_validator("auth")
    @classmethod
    def _auth(cls, v: str) -> str:
        try:
            raw = push.b64d(v)
        except ValueError:
            raise ValueError("auth")
        if len(v) > 30 or len(raw) != 16:
            raise ValueError("auth")
        return v


class OffIn(In):
    endpoint: str

    @field_validator("endpoint")
    @classmethod
    def _endpoint(cls, v: str) -> str:
        if not 1 <= len(v) <= 500:
            raise ValueError("endpoint")
        return v


@router.get("/config")
async def config(request: Request, user: AuthUser = Depends(current_user)):
    p = request.app.state.push
    return {"enabled": p.enabled, "public_key": p.public_key if p.enabled else None}


@router.post("/subscriptions", status_code=201)
async def subscribe(body: SubscribeIn, request: Request, user: AuthUser = Depends(current_user), sb: Supabase = Depends(db)):
    if not request.app.state.push.enabled:
        raise AppError(503, "push_unavailable", "התראות לטלפון עדיין לא זמינות")
    if not await push.wanted(sb, user.id):
        raise AppError(409, "notifications_off", "התראות כבויות בהגדרות. שנו שם ונסו שוב")
    h = push.endpoint_hash(body.endpoint)
    mine = await sb.select("push_subscriptions", {"owner_id": eq(user.id), "disabled_at": "is.null", "select": "id,endpoint_hash"})
    if h not in {r["endpoint_hash"] for r in mine} and len(mine) >= push.MAX_DEVICES:
        raise AppError(409, "too_many_devices", "יש כבר יותר מדי מכשירים עם התראות. כבו אותן באחד מהם")
    # a browser that was used by another account, or that was turned off, is taken over by this one (the service role may do only that); a new one is inserted with the user's own JWT
    if not await push.take_over(request.app.state.sb, user.id, h, body.p256dh, body.auth):
        await sb.insert("push_subscriptions", {"owner_id": str(user.id), "endpoint": body.endpoint, "endpoint_hash": h, "p256dh": body.p256dh, "auth": body.auth})
    return {"subscribed": True}


@router.post("/subscriptions/off")
async def unsubscribe(body: OffIn, user: AuthUser = Depends(current_user), sb: Supabase = Depends(db)):
    await sb.update("push_subscriptions", {"owner_id": eq(user.id), "endpoint_hash": f"eq.{push.endpoint_hash(body.endpoint)}"},
                    {"disabled_at": datetime.now(timezone.utc).isoformat()})  # nothing matched: already off, same answer
    return {"subscribed": False}
