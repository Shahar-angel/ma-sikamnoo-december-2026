"""Manual-copy notifications: nothing is sent. The link is made by the portal service; the notification row keeps only
the destination (the customer's phone) and a status, never the token or the URL."""
from enum import StrEnum
from uuid import UUID

from fastapi import APIRouter, Depends, Request

from app.api.deps import db, get_work_order
from app.core.auth import AuthUser, current_user
from app.core.errors import AppError
from app.models.work_order import WorkOrderStatus
from app.schemas.base import In
from app.services import audit, portal
from app.services.wrap import wrap
from app.services.supabase import Supabase, eq

router = APIRouter(tags=["notifications"])


class Kind(StrEnum):
    portal_link = "portal_link"
    completion = "completion"


class NotificationIn(In):
    type: Kind


@router.post("/work-orders/{work_order_id}/notifications", status_code=201)
async def create_notification(work_order_id: UUID, body: NotificationIn, request: Request,
                              user: AuthUser = Depends(current_user), sb: Supabase = Depends(db)):
    wo = await get_work_order(sb, work_order_id)  # ownership with the user's JWT first
    if wo["status"] == WorkOrderStatus.draft:
        raise AppError(409, "work_order_draft", "אי אפשר לשלוח קישור לעבודה שטרם נפתחה")
    if body.type == Kind.completion and wo["status"] not in (WorkOrderStatus.completed, WorkOrderStatus.closed):
        raise AppError(409, "not_completed", "הודעת סיום אפשרית רק לעבודה שהושלמה")
    customers = await sb.select("customers", {"id": eq(UUID(wo["customer_id"]))})
    if not customers:
        raise AppError(404, "not_found", "הפריט לא נמצא")
    name, phone = customers[0]["full_name"], customers[0]["phone"]
    link = await portal.create_link(request.app.state.sb, request.app.state.settings, user.id, work_order_id)
    row = await sb.insert("notifications", {"owner_id": str(user.id), "work_order_id": str(work_order_id),
                                            "notification_type": body.type.value, "destination": phone, "status": "manual_copy"})
    await audit.record(request.app.state.sb, user.id, work_order_id, "professional", "notification_manual_copy",
                       {"notification_id": row["id"], "type": body.type.value})
    title = wo["title"]
    prof = (await sb.select("profiles", {"id": eq(user.id)}) or [None])[0]
    wrapped = wrap(f"העבודה \"{title}\" הושלמה. הסיכום והפרטים בקישור שלמטה." if body.type == Kind.completion
                   else f"בעבודה \"{title}\" יש עדכון לצפייה ולאישור בקישור שלמטה.", name, prof)
    message, _, tail = wrapped.partition("\nטלפון: ")  # the phone line comes before the link: the link is alone on the last line (WhatsApp makes it tappable)
    url = link["url"]  # shown once, here only
    return {"notification_id": row["id"], "status": row["status"], "destination": phone, "message": message, "url": url,
            "copy_text": f"{message}\n{url}" + (f"\nטלפון: {tail}" if tail else ""), "expires_at": link["expires_at"]}
