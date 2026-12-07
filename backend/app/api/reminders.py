"""Reminder settings and the queue of one appointment, for the professional (JWT, RLS). Sending is not here: no route sends anything."""
from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from typing import Annotated

from pydantic import BaseModel, Field, StrictBool, StrictInt

from app.api.deps import db, page
from app.core.auth import AuthUser, current_user
from app.core.errors import NOT_FOUND, AppError
from app.core.exact import ExactRoute
from app.schemas.base import In
from app.services import audit
from app.services.reminders import build_text, local_text
from app.services.supabase import Supabase, eq

router = APIRouter(tags=["reminders"], route_class=ExactRoute)
DEFAULTS = {"day_before": True, "hours_before": 3}


class PrefsIn(In):
    day_before: StrictBool
    hours_before: Annotated[StrictInt, Field(ge=1, le=23)] | None  # null: off. The key is required, so a partial body cannot reset it


class PrefsOut(BaseModel):
    day_before: bool
    hours_before: int | None


async def _appointment(sb: Supabase, id: UUID) -> dict:
    rows = await sb.select("appointments", {"id": eq(id)})
    if not rows:
        raise NOT_FOUND
    return rows[0]


def _prefs(rows: list[dict]) -> dict:
    return PrefsOut.model_validate(rows[0] if rows else DEFAULTS).model_dump()


@router.get("/appointments/{id}/reminders")
async def get_reminders(id: UUID, p: dict = Depends(page), sb: Supabase = Depends(db)):
    a = await _appointment(sb, id)
    prefs = await sb.select("appointment_reminder_prefs", {"appointment_id": eq(id)})
    items = await sb.select("reminders", {**p, "appointment_id": eq(id), "order": "send_at.desc,id.desc",
                                          "select": "audience,channel,kind,send_at,status,simulated,error_code"})
    return {"prefs": _prefs(prefs), "items": items, "limit": int(p["limit"]), "offset": int(p["offset"]),
            "copy_text": await _copy_text(sb, a)}


async def _copy_text(sb: Supabase, a: dict) -> str | None:
    """The customer's reminder, ready to copy and send by hand (the app cannot know the customer's channel)."""
    if a["status"] != "confirmed" or datetime.fromisoformat(a["starts_at"]) <= datetime.now(timezone.utc):
        return None
    wo = (await sb.select("work_orders", {"id": eq(UUID(a["work_order_id"]))}))[0]
    cust = (await sb.select("customers", {"id": eq(UUID(wo["customer_id"]))}))[0]
    prof = (await sb.select("profiles", {"id": eq(UUID(a["owner_id"]))}))[0]
    return build_text({"audience": "customer", "kind": "hours_before", "appointment_kind": a["kind"], "appointment_status": a["status"],
                       "local_starts_at": local_text(datetime.fromisoformat(a["starts_at"])),
                       "business_name": prof.get("business_name") or "", "professional_name": prof["full_name"], "professional_phone": prof.get("phone"),
                       "customer_name": cust["full_name"]})


@router.put("/appointments/{id}/reminders", response_model=PrefsOut)
async def put_reminders(id: UUID, body: PrefsIn, request: Request, user: AuthUser = Depends(current_user), sb: Supabase = Depends(db)):
    a = await _appointment(sb, id)
    if a["status"] == "cancelled":
        raise AppError(409, "invalid_state", "הפגישה בוטלה")
    patch = body.model_dump()
    # insert-or-update through the professional's own rights: update first, insert when there is no row, and when a
    # concurrent insert wins the race (409) update again. The database then rebuilds the pending reminders.
    rows = await sb.update("appointment_reminder_prefs", {"appointment_id": eq(id)}, patch)
    if not rows:
        try:
            rows = [await sb.insert("appointment_reminder_prefs", {**patch, "appointment_id": str(id), "owner_id": str(user.id),
                                                                  "work_order_id": a["work_order_id"]})]
        except AppError as e:
            if e.status != 409:
                raise
            rows = await sb.update("appointment_reminder_prefs", {"appointment_id": eq(id)}, patch)
            if not rows:
                raise AppError(409, "status_changed", "ההגדרה השתנתה. רעננו ונסו שוב")
    await audit.record(request.app.state.sb, user.id, a["work_order_id"], "professional", "appointment_reminder_prefs",
                       {"id": str(id), **patch})
    return PrefsOut.model_validate(rows[0])
