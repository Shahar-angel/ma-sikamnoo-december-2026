"""The voice connection of the agent: open and end a session. With LIVE_VOICE off every route is 404.
Understanding is in /agent; nothing here writes a record or keeps what was said."""
from fastapi import APIRouter, Depends, Request
from pydantic import Field

from app.core.auth import AuthUser, current_user
from app.core.errors import NOT_FOUND, AppError
from app.schemas.base import In
from app.services.quota import daily_quota, voice_seconds

router = APIRouter(prefix="/ai/voice", tags=["live voice"])
MAX_OFFER = 32 * 1024
MIN_SESSION = 30  # seconds: less than this left this month is not worth opening


def enabled(request: Request, user: AuthUser = Depends(current_user)) -> AuthUser:
    if request.app.state.live is None:
        raise NOT_FOUND
    return user


class OfferIn(In):
    sdp: str = Field(min_length=1, max_length=MAX_OFFER)


@router.post("/session", status_code=201)
async def open_session(body: OfferIn, request: Request, user: AuthUser = Depends(enabled)):
    """The browser's SDP offer -> the provider's answer, with our fixed configuration. Capped per user and for everyone per day."""
    sdp = body.sdp.strip() + "\r\n"
    if not sdp.startswith("v=0") or "\nm=audio" not in sdp or "\nm=video" in sdp:  # voice only
        raise AppError(422, "validation_error", "הנתונים שנשלחו אינם תקינים")
    st, s = request.app.state, request.app.state.settings
    per_minute, per_user, everyone = st.live_limiters
    per_minute.hit(f"live:{user.id}")

    async def charge():
        cap = s.live_user_monthly_minutes * 60
        left = cap - await voice_seconds(request, str(user.id), 0, strict=True)
        if left < MIN_SESSION:
            raise AppError(429, "live_month", "נגמרו דקות השיחה לחודש הזה. אפשר להקליט או להקליד כמו תמיד")
        per_user.hit(f"live:{user.id}")  # in memory, in front of the database counters (which pass when the database cannot be asked)
        everyone.hit("live:all")
        await daily_quota(request, f"live:{user.id}", s.live_user_daily, strict=True)
        await daily_quota(request, "live:all", s.live_global_daily, strict=True)
        seconds = min(left, st.live.max_seconds)
        await voice_seconds(request, str(user.id), seconds, strict=True)  # reserved now, the unused part is given back when the session ends

        async def settle(unused: int) -> None:
            if unused > 0:
                await voice_seconds(request, str(user.id), -unused)

        return seconds, settle

    ours, answer, seconds = await st.live.start(str(user.id), sdp, charge)
    return {"id": ours, "sdp": answer, "max_seconds": seconds}


@router.delete("/session/{session_id}", status_code=204)
async def end_session(session_id: str, request: Request, user: AuthUser = Depends(enabled)):
    await request.app.state.live.end(str(user.id), session_id)  # someone else's or an ended one: nothing to do, the same answer
