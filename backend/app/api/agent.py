"""The app-wide voice agent's routes (docs/VOICE_AGENT_PLAN.md). With LIVE_VOICE off every one is 404 and the app is as before.
/agent/turn understands one turn; /agent/approve carries out a card the professional approved; neither keeps what was said."""
import asyncio
from datetime import datetime, timezone
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from pydantic import Field

from app.api.deps import db
from app.api.live import enabled
from app.core.auth import AuthUser
from app.core.errors import AppError
from app.core.exact import ExactRoute
from app.schemas.base import In
from app.services.agent import appguide, brain, catalogue, guide, store
from app.services.agent.api import Api
from app.services.agent.spoken import Said
from app.services.quota import daily_quota
from app.services.supabase import Supabase

router = APIRouter(prefix="/agent", tags=["agent"], route_class=ExactRoute)


class Turn(In):
    who: Literal["user", "agent"]
    text: str = Field(min_length=1, max_length=1500)


class Shown(In):
    id: UUID
    rev: int = Field(ge=1, le=2_000_000_000)


class Ids(In):
    customer_id: UUID | None = None
    work_order_id: UUID | None = None


class Asked(In):
    scope: str = Field(pattern=r"^(profile|[0-9a-f-]{36})$")
    key: str = Field(pattern=r"^[a-z_]{1,30}$")


class TurnIn(In):
    request_id: UUID
    transcript: list[Turn] = Field(default_factory=list, max_length=24)
    screen: str = Field("home", pattern=r"^[a-z-]{1,20}$")
    ids: Ids = Field(default_factory=Ids)
    cards: list[Shown] = Field(default_factory=list, max_length=5)
    start: bool = False
    subject: bool = False  # the ids are the customer the button beside it was pressed for
    asked: Asked | None = None  # echoed: the one question the last answer asked
    skipped: list[str] = Field(default_factory=list, max_length=100)  # "<job>:<field>" they do not have or want later
    dismissed: list[str] = Field(default_factory=list, max_length=100)  # lines of the guide they put off
    offer: UUID | None = None  # echoed from the last answer: a "כן" now is for that customer's next step


class RevIn(In):
    rev: int = Field(ge=1, le=2_000_000_000)


class ApproveIn(RevIn):
    id: UUID
    skipped: list[str] = Field(default_factory=list, max_length=100)


class CardIn(RevIn):
    fields: dict = Field(max_length=30)


async def _ctx(request: Request, user: AuthUser, sb: Supabase, turns=(), screen="home", ids=None) -> brain.Ctx:
    api = Api(request)
    c = brain.Ctx(api, sb, str(user.id), datetime.now(timezone.utc), await api.maybe("/profile"), screen, ids or {}, list(turns))
    c.email = user.email if user.email and catalogue.EMAIL.fullmatch(user.email) else None
    return c


UNRELATED_MAX = 3  # in a row, in one live conversation: then it ends, so it stops costing
BYE = "בשמחה, אני כאן כשתרצו לקדם את העבודות. סוגר בינתיים את השיחה, ובלחיצה חוזרים."
GOODBYE_SECONDS = 8  # the time to say it, before the server itself ends the session


def _count_unrelated(st, user: str, out: dict) -> None:
    """Counted here, per live session: the page is not trusted with a limit. A typed or recorded turn has no session and only gets the sentence."""
    session = st.live and st.live.active.get(user)
    if not session:
        return
    was, n = st.agent_unrelated.get(user, (None, 0))
    n = (n if was == session[0] else 0) + 1 if out["off_topic"] else 0
    st.agent_unrelated[user] = (session[0], n)
    if n < UNRELATED_MAX:
        return
    waiting = f" {out['cards'][0]['title']} מחכה על המסך." if out["cards"] else ""
    out["say"], out["hangup"] = BYE + waiting, True

    async def end():
        await asyncio.sleep(GOODBYE_SECONDS)
        if st.agent_unrelated.get(user) == (session[0], n):  # nothing relevant was said since
            closing = f"closing:{user}"  # past this point a new turn must not cancel the closing half way; the dict keeps the task alive
            st.agent_ending[closing] = st.agent_ending.pop(user, None)
            try:
                await st.live.end(user, session[0])
            finally:
                st.agent_ending.pop(closing, None)

    st.agent_ending[user] = asyncio.create_task(end())


@router.post("/turn")
async def turn(body: TurnIn, request: Request, user: AuthUser = Depends(enabled), sb: Supabase = Depends(db)):
    st = request.app.state
    seen: dict = st.agent_replies
    key = (str(user.id), str(body.request_id))
    if key in seen:  # the same request again (a retry after a lost answer): the same answer, nothing runs twice
        if seen[key] is None:
            raise AppError(409, "in_progress", "עוד רגע")
        return seen[key]
    st.agent_limiters[0].hit(f"agent:{user.id}")
    st.agent_limiters[1].hit(f"agent:{user.id}")
    st.agent_limiters[2].hit("agent:all")
    await daily_quota(request, f"agent:{user.id}", st.settings.agent_user_daily)
    await daily_quota(request, "agent:all", st.settings.agent_global_daily)
    seen[key] = None
    try:
        if pending := st.agent_ending.pop(str(user.id), None):  # they spoke again: the goodbye is off before this turn is understood
            pending.cancel()
        c = await _ctx(request, user, sb, [t.model_dump() for t in body.transcript], body.screen,
                       {k: str(v) for k, v in body.ids.model_dump().items() if v})
        c.subject, c.offer = body.subject, body.offer and str(body.offer)
        c.asked = body.asked and body.asked.model_dump()
        c.skipped, c.dismissed = {x[:80] for x in body.skipped}, {x[:120] for x in body.dismissed}
        out = await brain.turn(c, st.agent_model, [{"id": str(s.id), "rev": s.rev} for s in body.cards], body.start)
        _count_unrelated(st, str(user.id), out)
    except BaseException:
        seen.pop(key, None)
        raise
    seen[key] = out
    while len(seen) > 500:  # shortcut: in memory, one server process; a table when there are several
        seen.pop(next(iter(seen)))
    return out


@router.post("/approve")
async def approve(body: ApproveIn, request: Request, user: AuthUser = Depends(enabled), sb: Supabase = Depends(db)):
    """A PRESS on a card. Voice approval goes through /turn and can never reach a sensitive card."""
    c = await _ctx(request, user, sb)
    c.skipped = {x[:80] for x in body.skipped}
    row = await store.get(sb, body.id)
    done = await brain.execute(c, row, body.rev, "press")
    hint, waiting = "", None
    if not done["already"]:
        if row["result"]["action"] == "set_profile":
            c.profile = await c.api.maybe("/profile")
        left = await store.open_items(sb, str(user.id))
        if left:
            waiting = brain.card_of(left[0])
            hint = f"נשאר: {brain.spoken(waiting)}"
        else:
            hint = await brain.next_hint(c, row["result"], done["page"])
    return {**done, "say": f"{'כבר נשמר' if done['already'] else 'נשמר'}: {done['title']}. {hint}".strip(), "offer": c.offered, "next": waiting, "ask": c.asking,
            "items": [brain.summary(i) for i in await store.open_items(sb, str(user.id))]}


@router.get("/guide")
async def guide_line(request: Request, screen: str = Query("home", pattern=r"^[a-z-]{1,20}$"), customer_id: UUID | None = None, work_order_id: UUID | None = None,
                     dismissed: list[str] = Query(default=[], max_length=100), user: AuthUser = Depends(enabled), sb: Supabase = Depends(db)):
    """The one written line of the agent row: no model, no voice, nothing spent."""
    ids = {k: str(v) for k, v in (("customer_id", customer_id), ("work_order_id", work_order_id)) if v}
    c = await _ctx(request, user, sb, screen=screen, ids=ids)
    got = await guide.entries(c, set(dismissed))
    e = got[0] if got else guide.idle(c)
    name = guide.first_name(c.profile) if screen == "home" else ""
    return {"text": f"{name}, {guide.text_of(e)}" if name else guide.text_of(e), "label": e["label"], "href": e["href"], "sig": e["sig"], "about": appguide.SCREENS.get(screen, ("", ""))[1]}


@router.get("/items")
async def items(request: Request, user: AuthUser = Depends(enabled), sb: Supabase = Depends(db)):
    rows = await store.open_items(sb, str(user.id))
    if any(i["result"].get("needs_profile") for i in rows):
        await brain.unlock(await _ctx(request, user, sb), rows)
    return {"items": [brain.summary(i) for i in rows], "cards": [brain.card_of(i) for i in rows]}


@router.post("/items/{item_id}/drop")
async def drop(item_id: UUID, body: RevIn, user: AuthUser = Depends(enabled), sb: Supabase = Depends(db)):
    row = await store.get(sb, item_id)
    if row["status"] in store.OPEN and (row["rev"] != body.rev or not await store.change(sb, row, "dismissed")):
        raise AppError(409, "status_changed", "הנושא השתנה. רעננו ונסו שוב")
    return {"dropped": True}


@router.post("/card/{item_id}")
async def edit_card(item_id: UUID, body: CardIn, request: Request, user: AuthUser = Depends(enabled), sb: Supabase = Depends(db)):
    """A correction by hand. Typed values need not have been said; the form rules still apply."""
    row = await store.get(sb, item_id)
    if row["status"] not in store.OPEN or row["rev"] != body.rev:
        raise AppError(409, "status_changed", "הכרטיס השתנה. בדקו אותו שוב")
    c = await _ctx(request, user, sb)
    action = catalogue.ACTIONS[row["result"]["action"]]
    c.said = Said([], c.now)
    new = {}
    for k, v in body.fields.items():
        if k not in action.fields:
            raise AppError(422, "validation_error", "הנתונים שנשלחו אינם תקינים")
        if v in (None, "", []):
            row["result"]["fields"].pop(k, None)
            continue
        value = catalogue.typed(k, v, c.now)
        if value is None:
            raise AppError(422, "validation_error", f"הערך בשדה \"{catalogue.FIELDS[k][1]}\" אינו תקין")
        new[k] = value
    saved = await brain.save_proposal(c, action, row, {}, new, [])
    return {"card": brain.card_of(saved)}
