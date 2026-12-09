"""Home's "חדש מהלקוחות": what the customers decided since the professional last marked it seen.
Source: the customer-authored work events (approvals, appointment answers, questions, feedback). The watermark lives on the profile, so it is right on every device."""
from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import AwareDatetime

from app.api.deps import db
from app.core.auth import AuthUser, current_user
from app.core.errors import NOT_FOUND
from app.models.records import EventType, SourceType
from app.schemas.base import In
from app.services import ics
from app.services.supabase import IS_NULL, Supabase, any_ids, any_of, eq

router = APIRouter(prefix="/customer-news", tags=["news"])
TYPES = {EventType.approval, EventType.appointment, EventType.customer_communication}
FROM_CUSTOMER = {SourceType.original, SourceType.customer_approved}  # the database writes the professional's own appointment events as professional_confirmed
NEEDS_ACTION = ("הלקוח דחה", "הלקוח ביקש מועד אחר")
MAX_UNSEEN = 20  # shortcut: the newest 100 customer events are read, the newest 20 unseen shown; raise when a professional has more than that between visits


class SeenIn(In):
    up_to: AwareDatetime  # the created_at of the newest item the page showed: later items stay unseen


@router.get("")
async def customer_news(user: AuthUser = Depends(current_user), sb: Supabase = Depends(db)):
    prof = await sb.select("profiles", {"id": eq(user.id)})
    if not prof:
        raise NOT_FOUND
    seen = prof[0].get("news_seen_at")
    rows = await sb.select("work_events", {"created_by": IS_NULL, "event_type": any_of(TYPES), "source_type": any_of(FROM_CUSTOMER),
                                           "order": "created_at.desc,id.desc", "limit": "100"})
    rows = [r for r in rows if seen is None or ics.ts(r["created_at"]) > ics.ts(seen)][:MAX_UNSEEN]
    if not rows:
        return {"items": []}
    wos = {w["id"]: w for w in await sb.select("work_orders", {"id": any_ids({UUID(str(r["work_order_id"])) for r in rows}), "select": "id,customer_id"})}
    names = {c["id"]: c["full_name"] for c in await sb.select("customers", {"id": any_ids({UUID(str(w["customer_id"])) for w in wos.values()}), "select": "id,full_name"})} if wos else {}
    items = []
    for r in rows:
        w = wos.get(r["work_order_id"])
        if w is None:
            continue
        items.append({"id": r["id"], "created_at": r["created_at"], "text": r["description"], "work_order_id": r["work_order_id"],
                      "customer_id": w["customer_id"], "customer_name": names.get(w["customer_id"], "לקוח"),
                      "kind": "feedback" if r["source_reference"] == "feedback" else "answer",
                      "needs_action": r["description"].startswith(NEEDS_ACTION)})
    return {"items": items}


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
