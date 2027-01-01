"""Appointments for the professional (JWT, RLS). The customer's side is in the portal. The state machine is the database's:
this layer validates, makes every change conditional on the version and status that were shown, and audits."""
from datetime import datetime, timedelta, timezone
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, Query, Request, Response

from app.services.agent.flow import latest_estimate
from app.api.deps import db, get_work_order, page
from app.core.auth import AuthUser, current_user
from app.core.errors import NOT_FOUND, AppError
from app.core.exact import ExactRoute
from app.models.records import AppointmentStatus as S
from app.schemas.appointments import (AppointmentIn, AppointmentOut, CancelIn, MyAppointmentOut, Reschedule, check_future)
from app.services import audit, ics, push
from app.services.wrap import profile_flags
from app.services.supabase import Supabase, any_ids, any_of, eq, gte, lt

router = APIRouter(tags=["appointments"], route_class=ExactRoute)
MAX_RANGE = timedelta(days=92)
ICS_HEADERS = {"Content-Disposition": 'attachment; filename="appointment.ics"'}  # fixed: nothing from the data goes in a header


def out(row: dict, model=AppointmentOut):
    return model.model_validate({**row, "needs_customer_approval": row["status"] == S.proposed})


async def _one(sb: Supabase, id: UUID) -> dict:
    rows = await sb.select("appointments", {"id": eq(id)})
    if not rows:
        raise NOT_FOUND
    return rows[0]


@router.post("/work-orders/{work_order_id}/appointments", response_model=AppointmentOut, status_code=201)
async def create_appointment(work_order_id: UUID, body: AppointmentIn, request: Request, bg: BackgroundTasks,
                             user: AuthUser = Depends(current_user), sb: Supabase = Depends(db)):
    await get_work_order(sb, work_order_id)
    check_future(body.starts_at)
    if body.kind == "diagnosis" and not (await profile_flags(sb))["diagnosis_enabled"]:  # the profile switch is the server's rule too, not only the screen's
        raise AppError(422, "diagnosis_disabled", "ביקורי אבחון כבויים בפרופיל. אפשר לקבוע ביקור לעבודה")
    # status, version, location, fee, VAT and the actor are the database's; the owner comes from the JWT
    row = await sb.insert("appointments", {**body.model_dump(mode="json"), "owner_id": str(user.id), "work_order_id": str(work_order_id)})
    await audit.record(request.app.state.sb, user.id, work_order_id, "professional", "appointment_created",
                       {"id": row["id"], "kind": row["kind"], "version": row["version"]})
    bg.add_task(push.notify_customer, request.app.state, user.id, work_order_id, row["status"] == S.proposed)
    return out(row)


@router.get("/work-orders/{work_order_id}/appointments")
async def list_work_order_appointments(work_order_id: UUID, p: dict = Depends(page), sb: Supabase = Depends(db)):
    await get_work_order(sb, work_order_id)
    rows = await sb.select("appointments", {**p, "work_order_id": eq(work_order_id), "order": "starts_at.asc,id.asc"})
    return {"items": [out(r) for r in rows], "limit": int(p["limit"]), "offset": int(p["offset"])}


@router.get("/appointments")
async def my_appointments(from_: datetime = Query(alias="from"), to: datetime | None = None, include_cancelled: bool = False,
                          p: dict = Depends(page), sb: Supabase = Depends(db)):
    """`from` is required: the start of "today" in Israel needs tz data this service does not ship."""
    bad = AppError(422, "invalid_range", "טווח התאריכים אינו תקין (עם אזור זמן, עד 92 יום)")
    lo = from_
    try:  # extreme years and offsets overflow in the arithmetic or the UTC conversion
        hi = to or lo + timedelta(days=31)
        if lo.tzinfo is None or hi.tzinfo is None or hi <= lo or hi - lo > MAX_RANGE or not (2000 <= lo.year <= 2100 and 2000 <= hi.year <= 2100):
            raise bad
        window = f"(starts_at.{gte(lo)},starts_at.{lt(hi)})"
    except OverflowError:
        raise bad
    params = {**p, "and": window, "order": "starts_at.asc,id.asc"}
    if not include_cancelled:
        params["status"] = any_of(set(S) - {S.cancelled})
    rows = await sb.select("appointments", params)
    orders = {o["id"]: o for o in await sb.select("work_orders", {"id": any_ids({UUID(r["work_order_id"]) for r in rows})})} if rows else {}
    custs = {c["id"]: c for c in await sb.select("customers", {"id": any_ids({UUID(o["customer_id"]) for o in orders.values()})})} if orders else {}
    ags = {}
    if orders:
        for g in await sb.select("work_agreements", {"work_order_id": any_ids({UUID(i) for i in orders}), "order": "created_at.asc,id.asc", "limit": "1000"}):
            ags.setdefault(g["work_order_id"], []).append(g)
    items = []
    for r in rows:
        o = orders.get(r["work_order_id"], {})
        c = custs.get(o.get("customer_id"), {})
        ag = latest_estimate(ags.get(r["work_order_id"], []))
        state = ag["status"] if ag and ag["status"] in ("approved", "pending", "rejected") else "after_diagnosis" if r["kind"] == "diagnosis" else None
        items.append(out({**r, "work_order_title": o.get("title"), "customer_id": c.get("id"), "customer_name": c.get("full_name"), "customer_phone": c.get("phone"), "estimate": state},
                         MyAppointmentOut))
    return {"items": items, "limit": int(p["limit"]), "offset": int(p["offset"])}


async def _change(request: Request, bg: BackgroundTasks, user: AuthUser, sb: Supabase, id: UUID, version: int, patch: dict, action: str):
    row = await _one(sb, id)
    if row["version"] != version:
        raise AppError(409, "stale_version", "הפגישה עודכנה. רעננו ונסו שוב")
    if row["status"] == S.cancelled:
        raise AppError(409, "invalid_state", "הפגישה בוטלה")
    if "starts_at" in patch and ics.ts(row["starts_at"]) == ics.ts(patch["starts_at"]):
        raise AppError(409, "no_change", "המועד החדש זהה למועד הנוכחי")
    # conditional on the version and status we validated against: a customer response in between matches nothing
    rows = await sb.update("appointments", {"id": eq(id), "version": eq(version), "status": eq(S(row["status"]))}, patch)
    if not rows:
        raise AppError(409, "status_changed", "הפגישה השתנתה. רעננו ונסו שוב")
    await audit.record(request.app.state.sb, user.id, row["work_order_id"], "professional", action,
                       {"id": str(id), "from_version": version, "version": rows[0]["version"], "status": rows[0]["status"]})
    bg.add_task(push.notify_customer, request.app.state, user.id, UUID(row["work_order_id"]), rows[0]["status"] == S.proposed)
    return out(rows[0])


@router.post("/appointments/{id}/reschedule", response_model=AppointmentOut)
async def reschedule(id: UUID, body: Reschedule, request: Request, bg: BackgroundTasks, user: AuthUser = Depends(current_user),
                     sb: Supabase = Depends(db)):
    check_future(body.starts_at)
    return await _change(request, bg, user, sb, id, body.version, {"starts_at": body.starts_at.astimezone(timezone.utc).isoformat()},
                         "appointment_rescheduled")


@router.post("/appointments/{id}/cancel", response_model=AppointmentOut)
async def cancel(id: UUID, body: CancelIn, request: Request, bg: BackgroundTasks, user: AuthUser = Depends(current_user),
                 sb: Supabase = Depends(db)):
    return await _change(request, bg, user, sb, id, body.version, {"status": S.cancelled.value}, "appointment_cancelled")


@router.get("/appointments/{id}/calendar.ics")
async def calendar(id: UUID, sb: Supabase = Depends(db)):
    a = await _one(sb, id)
    wo = (await sb.select("work_orders", {"id": eq(UUID(a["work_order_id"]))}))[0]
    c = (await sb.select("customers", {"id": eq(UUID(wo["customer_id"]))}))[0]
    summary = f"{ics.KIND_LABEL[a['kind']]} - {c['full_name']} {c['phone']}"
    return Response(ics.render(a, summary, a["location"]), media_type="text/calendar; charset=utf-8", headers=ICS_HEADERS)
