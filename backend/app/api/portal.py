"""Portal links (professional JWT) and the customer portal (X-Portal-Token only: no cookies, no query tokens).
Cache-Control and Referrer-Policy are set for every /api/v1 response by the guard middleware."""
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, Request, Response

from app.api.deps import db, get_work_order
from app.api.push import SubscribeIn
from app.core.auth import AuthUser, current_user
from app.core.errors import AppError
from app.models.work_order import WorkOrderStatus
from app.schemas.appointments import ResponseIn
from app.schemas.portal import AnswerIn, DecisionIn, EmailIn, FeedbackIn
from app.services import portal, push
from app.services.supabase import Supabase

def attach_after(request: Request, bg: BackgroundTasks) -> None:
    request.state.after = bg  # the services queue the professional's push here: it runs after the customer's answer is sent


router = APIRouter(tags=["portal"], dependencies=[Depends(attach_after)])


@router.post("/work-orders/{work_order_id}/portal-link", status_code=201)
async def create_link(work_order_id: UUID, request: Request, bg: BackgroundTasks, user: AuthUser = Depends(current_user), sb: Supabase = Depends(db)):
    wo = await get_work_order(sb, work_order_id)  # ownership, with the user's JWT, before any service-role call
    if wo["status"] == WorkOrderStatus.draft:
        raise AppError(409, "work_order_draft", "אי אפשר לשלוח קישור לעבודה שטרם נפתחה")
    out = await portal.create_link(request.app.state.sb, request.app.state.settings, user.id, work_order_id)
    # the one place the customer's phone is told of something new: every send press makes a link; saving or "נכון" alone does not
    waiting = await portal.request_for_owner(sb, user.id, work_order_id)
    if waiting["parts"] and not waiting["expired"]:
        bg.add_task(push.notify_customer, request.app.state, user.id, work_order_id, True)
    return {"url": out["url"], "expires_at": out["expires_at"]}  # the only time the token is shown


@router.delete("/work-orders/{work_order_id}/portal-link")
async def revoke_link(work_order_id: UUID, request: Request, user: AuthUser = Depends(current_user), sb: Supabase = Depends(db)):
    await get_work_order(sb, work_order_id)
    return {"revoked": await portal.revoke_links(request.app.state.sb, user.id, work_order_id)}


@router.get("/portal")
async def view(request: Request):
    return await portal.portal_view(request)


@router.get("/work-orders/{work_order_id}/request")
async def waiting_request(work_order_id: UUID, user: AuthUser = Depends(current_user), sb: Supabase = Depends(db)):
    await get_work_order(sb, work_order_id)
    return await portal.request_for_owner(sb, user.id, work_order_id)


@router.post("/portal/answer")
async def answer(body: AnswerIn, request: Request):
    return await portal.answer(request, body)


@router.post("/portal/decisions")
async def decide(body: DecisionIn, request: Request):
    return await portal.decide(request, body)


@router.post("/portal/feedback", status_code=201)
async def feedback(body: FeedbackIn, request: Request):
    return await portal.feedback(request, body.text)


@router.post("/portal/updates/{update_id}/seen")
async def update_seen(update_id: UUID, request: Request):
    return await portal.update_seen(request, update_id)


@router.post("/portal/updates/{update_id}/question")
async def update_question(update_id: UUID, request: Request):
    return await portal.update_question(request, update_id)


@router.post("/portal/email")
async def add_email(body: EmailIn, request: Request):
    return await portal.add_email(request, body.email)


@router.get("/portal/attachments/{attachment_id}/url")
async def attachment_url(attachment_id: UUID, request: Request):
    return await portal.attachment_url(request, attachment_id)


@router.post("/portal/appointments/{appointment_id}/response")
async def appointment_response(appointment_id: UUID, body: ResponseIn, request: Request):
    return await portal.appointment_response(request, appointment_id, body)


@router.get("/portal/appointments/{appointment_id}/calendar.ics")
async def appointment_calendar(appointment_id: UUID, request: Request):
    return Response(await portal.appointment_ics(request, appointment_id), media_type="text/calendar; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="appointment.ics"'})


# the customer's side of the app. All under /portal/: the same token header, rate limits and single 404
@router.post("/portal/app", status_code=201)
async def app_create(request: Request):
    return await portal.app_create(request)


@router.get("/portal/app")
async def app_card(request: Request):
    return await portal.app_card(request)


@router.post("/portal/app/remove")
async def app_remove(request: Request):
    return await portal.app_remove(request)


@router.get("/portal/push")
async def push_config(request: Request):
    return await portal.push_config(request)


@router.post("/portal/push", status_code=201)
async def push_on(body: SubscribeIn, request: Request):
    return await portal.push_on(request, body)


@router.post("/portal/push/off")
async def push_off(request: Request):
    return await portal.push_off(request)
