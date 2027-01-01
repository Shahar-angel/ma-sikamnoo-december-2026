"""Home's "חדש מהלקוחות": what the customers decided since the professional last marked it seen.
Source: the customer-authored work events (approvals, appointment answers, questions, feedback). The watermark lives on the profile, so it is right on every device."""
import re
from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import AwareDatetime

from app.api.deps import db
from app.core.auth import AuthUser, current_user
from app.core.errors import NOT_FOUND, AppError
from app.models.records import EventType, SourceType
from app.models.work_order import WorkOrderStatus
from app.schemas.base import In
from app.services import ics
from app.services.supabase import IS_NULL, Supabase, any_ids, any_of, eq

router = APIRouter(prefix="/customer-news", tags=["news"])
TYPES = {EventType.approval, EventType.appointment, EventType.customer_communication}
FROM_CUSTOMER = {SourceType.original, SourceType.customer_approved}  # the database writes the professional's own appointment events as professional_confirmed
NEEDS_ACTION = ("הלקוח דחה", "הלקוח ביקש מועד אחר")
PART_WORD = {"agreement": "ההצעה", "change_request": "התוספת", "permission": "העבודה הנוספת"}
MAX_UNSEEN = 20  # shortcut: the newest 100 customer events are read, the newest 20 unseen shown; raise when a professional has more than that between visits


class SeenIn(In):
    up_to: AwareDatetime  # the created_at of the newest item the page showed: later items stay unseen


AMOUNT_ILS = re.compile(r"(\d+(?:\.\d+)?) ILS\b")


def shekel_text(text: str) -> str:
    """The database writes "סכום 1392.40 ILS" into the event text; the professional reads "סכום ₪1,392.40" (Israeli grouping, symbol, no code)."""
    return AMOUNT_ILS.sub(lambda m: "₪" + (f"{int(m.group(1).split('.')[0]):,}" + ("." + m.group(1).split(".")[1] if "." in m.group(1) and not m.group(1).endswith(".00") else "")), text)


APPT_REF = re.compile(r"^appointment ([0-9a-f-]{36}) v([0-9]{1,9})$")


def is_handled(ev: dict, wo: dict | None, appt: dict | None, later: list[str]) -> bool:
    """Has the professional dealt with an item that needed him? Derived from the data, never from a click:
    - the job is completed or closed: yes (nothing left to answer);
    - "הלקוח ביקש מועד אחר" / an appointment "הלקוח דחה": yes once the appointment moved past the version the customer acted on (every professional action on it bumps the version: a new time, a cancel), or it is gone;
    - an estimate/change/permission "הלקוח דחה": yes once the professional created a newer agreement or change request on that job after the rejection.
    `later` is the created_at of every agreement and change request of the job."""
    if wo is None or wo["status"] in (WorkOrderStatus.completed.value, WorkOrderStatus.closed.value):
        return True
    if ev["event_type"] == EventType.appointment.value:
        m = APPT_REF.match(ev.get("source_reference") or "")
        return appt is None or m is None or appt["version"] > int(m.group(2))
    return any(ics.ts(c) > ics.ts(ev["created_at"]) for c in later)


def answers(rows: list[dict]) -> list[list[dict]]:
    """One answer of the customer is one news item, however many parts it had (an approval or a visit event each)."""
    out: list[list[dict]] = []
    for r in rows:
        head = out[-1][0] if out else None
        if (head and r["event_type"] != EventType.customer_communication.value and head["event_type"] != EventType.customer_communication.value
                and r["work_order_id"] == head["work_order_id"] and r["created_at"] == head["created_at"]  # one transaction: one time
                and r["description"].startswith(NEEDS_ACTION) == head["description"].startswith(NEEDS_ACTION)):
            out[-1].append(r)
        else:
            out.append([r])
    return out


def one_line(group: list[dict], declined: bool) -> str:
    if len(group) == 1:
        return shekel_text(group[0]["description"])
    said = [("המועד" if e["event_type"] == EventType.appointment.value else PART_WORD.get((e.get("source_reference") or "").split(" ")[0], "")) for e in group]
    said = sorted(dict.fromkeys(filter(None, said)), key=["המועד", "ההצעה", "התוספת", "העבודה הנוספת"].index)
    return ("הלקוח לא אישר: " if declined else "הלקוח אישר: ") + " ו".join(said)


def handled_part(ev: dict, wo: dict, appts: dict, later: list[str], resent: list[str]) -> bool:
    """is_handled, and also: a new visit set after a "no" (the same time, sent again) answers it."""
    m = APPT_REF.match(ev.get("source_reference") or "")
    return is_handled(ev, wo, appts.get(m.group(1)) if m else None, later) or (
        ev["event_type"] == EventType.appointment.value and any(ics.ts(c) > ics.ts(ev["created_at"]) for c in resent))


@router.get("")
async def customer_news(user: AuthUser = Depends(current_user), sb: Supabase = Depends(db)):
    prof = await sb.select("profiles", {"id": eq(user.id)})
    if not prof:
        raise NOT_FOUND
    seen = prof[0].get("news_seen_at")
    rows = await sb.select("work_events", {"created_by": IS_NULL, "event_type": any_of(TYPES), "source_type": any_of(FROM_CUSTOMER),
                                           "order": "created_at.desc,id.desc", "limit": "100"})
    if not rows:
        return {"items": []}
    opened = {str(r["event_id"]) for r in await sb.select("news_seen", {"event_id": any_ids({UUID(str(r["id"])) for r in rows}), "select": "event_id"})}
    wos = {w["id"]: w for w in await sb.select("work_orders", {"id": any_ids({UUID(str(r["work_order_id"])) for r in rows}), "select": "id,customer_id,status"})}
    act = [r for r in rows if r["description"].startswith(NEEDS_ACTION) and r["work_order_id"] in wos]
    appts, later, resent = {}, {}, {}
    if act:
        ids = {UUID(m.group(1)) for r in act if (m := APPT_REF.match(r.get("source_reference") or ""))}
        if ids:
            appts = {a["id"]: a for a in await sb.select("appointments", {"id": any_ids(ids), "select": "id,version"})}
        woids = any_ids({UUID(str(r["work_order_id"])) for r in act})
        for a in await sb.select("appointments", {"work_order_id": woids, "select": "work_order_id,created_at", "limit": "1000"}):
            resent.setdefault(a["work_order_id"], []).append(a["created_at"])
        for t in ("work_agreements", "change_requests"):
            for x in await sb.select(t, {"work_order_id": woids, "select": "work_order_id,created_at", "limit": "1000"}):
                later.setdefault(x["work_order_id"], []).append(x["created_at"])
    names = {c["id"]: c["full_name"] for c in await sb.select("customers", {"id": any_ids({UUID(str(w["customer_id"])) for w in wos.values()}), "select": "id,full_name"})} if wos else {}
    items = []
    for group in answers(rows):
        r = group[0]
        w = wos.get(r["work_order_id"])
        if w is None:
            continue
        needs = r["description"].startswith(NEEDS_ACTION)
        done = needs and any(handled_part(e, w, appts, later.get(r["work_order_id"], []), resent.get(r["work_order_id"], [])) for e in group)
        fresh = (seen is None or ics.ts(r["created_at"]) > ics.ts(seen)) and not any(str(e["id"]) in opened for e in group)
        if not (fresh or (needs and not done)):  # seen, opened, or older than "mark all": gone, unless it still waits for the professional
            continue
        items.append({"id": r["id"], "created_at": r["created_at"], "text": one_line(group, needs), "work_order_id": r["work_order_id"],
                      "customer_id": w["customer_id"], "customer_name": names.get(w["customer_id"], "לקוח"),
                      "kind": "feedback" if r["source_reference"] == "feedback" else "answer",
                      "needs_action": needs and not done, "handled": bool(done),
                      "message": r["event_type"] == EventType.customer_communication.value})
    return {"items": items[:MAX_UNSEEN]}


@router.post("/{event_id}/seen")
async def mark_one_seen(event_id: UUID, user: AuthUser = Depends(current_user), sb: Supabase = Depends(db)):
    """The professional opened this item: it leaves home (an item that still needs him comes back until it is handled, see is_handled)."""
    try:
        await sb.insert("news_seen", {"owner_id": str(user.id), "event_id": str(event_id)})
    except AppError as e:
        if e.status == 403:
            raise NOT_FOUND  # not an event of this professional: the same answer as one that does not exist
        if e.status != 409:  # already marked: fine
            raise
    return {"seen": True}


@router.post("/seen")
async def mark_seen(body: SeenIn, user: AuthUser = Depends(current_user), sb: Supabase = Depends(db)):
    prof = await sb.select("profiles", {"id": eq(user.id)})
    if not prof:
        raise NOT_FOUND
    cur = prof[0].get("news_seen_at")
    up = min(body.up_to.astimezone(timezone.utc), datetime.now(timezone.utc))  # never in the future: it would hide what comes next
    if cur is not None and ics.ts(cur) >= up:
        return {"seen_at": cur}
    rows = await sb.update("profiles", {"id": eq(user.id)}, {"news_seen_at": up.isoformat()})
    return {"seen_at": rows[0]["news_seen_at"] if rows else up.isoformat()}
