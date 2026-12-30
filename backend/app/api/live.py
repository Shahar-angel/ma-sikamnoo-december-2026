"""Live voice conversation: open and end a session, and the summary the agent says. With LIVE_VOICE off every route is 404.
Understanding and the card stay in /ai/propose-work-order; nothing here writes a record or keeps what was said."""
from fastapi import APIRouter, Depends, Request
from pydantic import Field

from app.core.auth import AuthUser, current_user
from app.core.errors import NOT_FOUND, AppError
from app.schemas.base import In
from app.services import live
from app.services.quota import daily_quota

router = APIRouter(prefix="/ai/voice", tags=["live voice"])
MAX_OFFER = 32 * 1024


def enabled(request: Request, user: AuthUser = Depends(current_user)) -> AuthUser:
    if request.app.state.live is None:
        raise NOT_FOUND
    return user


class OfferIn(In):
    sdp: str = Field(min_length=1, max_length=MAX_OFFER)


class Item(In):
    description: str = Field(max_length=200)
    amount: str = Field(max_length=13, pattern=r"^[0-9]{1,10}(\.[0-9]{1,2})?$")


class Card(In):
    name: str = Field("", max_length=300)
    phone: str = Field("", max_length=30)
    address: str = Field("", max_length=300)
    title: str = Field("", max_length=300)
    when: str = Field("", max_length=60)
    question: str = Field("", max_length=500)
    items: list[Item] = Field(default_factory=list, max_length=50)


class SayIn(In):
    card: Card
    before: Card | None = None
    asked: list[str] = Field(default_factory=list, max_length=20)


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
        per_user.hit(f"live:{user.id}")  # in memory, in front of the database counters (which pass when the database cannot be asked)
        everyone.hit("live:all")
        await daily_quota(request, f"live:{user.id}", s.live_user_daily)
        await daily_quota(request, "live:all", s.live_global_daily)

    ours, answer = await st.live.start(str(user.id), sdp, charge)
    return {"id": ours, "sdp": answer, "max_seconds": st.live.max_seconds}


@router.delete("/session/{session_id}", status_code=204)
async def end_session(session_id: str, request: Request, user: AuthUser = Depends(enabled)):
    await request.app.state.live.end(str(user.id), session_id)  # someone else's or an ended one: nothing to do, the same answer


@router.post("/say")
async def summary(body: SayIn, request: Request, user: AuthUser = Depends(enabled)):
    for lim in request.app.state.field_text_limiters:
        lim.hit(f"ft:{user.id}")
    text, ask = live.say(body.card, body.before, body.asked)
    return {"say": text, "ask": ask}
