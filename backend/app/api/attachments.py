import logging
import uuid
from uuid import UUID

from fastapi import APIRouter, Depends, Form, UploadFile

from app.api.deps import db, get_work_order, page
from app.core.auth import AuthUser, current_user
from app.core.errors import NOT_FOUND, AppError
from app.models.records import EventType, SourceType
from app.schemas.records import AttachmentOut
from app.services import files
from app.services.supabase import Supabase, eq

log = logging.getLogger("app")
SIGN_SECONDS = 120
CHUNK = 64 * 1024


def build_router(max_file: int) -> APIRouter:
    """A factory only so the upload limit comes from settings (25MB by default; tests use a small one)."""
    router = APIRouter(tags=["attachments"])

    @router.post("/work-orders/{work_order_id}/attachments", status_code=201, max_body_size=max_file + files.FRAMING)
    async def upload(work_order_id: UUID, file: UploadFile, event_id: UUID | None = Form(None), show_to_customer: bool = Form(False),
                     user: AuthUser = Depends(current_user), sb: Supabase = Depends(db)):
        await get_work_order(sb, work_order_id)
        if event_id and not await sb.select("work_events", {"id": eq(event_id), "work_order_id": eq(work_order_id)}):
            raise AppError(422, "invalid_reference", "האירוע אינו שייך לעבודה זו")
        if (file.size or 0) > max_file:
            raise AppError(413, "payload_too_large", "הקובץ גדול מדי")
        found = files.detect(await file.read(32))
        if not found:  # the declared content type is ignored on purpose
            raise AppError(415, "unsupported_file_type", "סוג הקובץ אינו נתמך")
        mime, ext = found
        name = files.clean_name(file.filename)
        await file.seek(0)
        path = f"{user.id}/{work_order_id}/{uuid.uuid4()}.{ext}"  # the file name never enters the path

        async def chunks():
            while c := await file.read(CHUNK):
                yield c

        await sb.upload(path, mime, file.size, chunks())  # the user's JWT; insert only, no upsert
        try:
            if not event_id:  # a file needs an event; it is INTERNAL unless the professional chose to show it (the portal lists only files of customer events)
                event_id = UUID((await sb.insert("work_events", {
                    "owner_id": str(user.id), "work_order_id": str(work_order_id), "event_type": EventType.file.value,
                    "visibility": "customer" if show_to_customer else "internal",
                    "description": f"הועלה קובץ: {name}", "source_type": SourceType.original.value, "created_by": str(user.id)}))["id"])
            return await sb.insert("attachments", {
                "owner_id": str(user.id), "work_order_id": str(work_order_id), "event_id": str(event_id),
                "file_name": name, "file_type": mime, "storage_path": path})
        except AppError:
            # objects cannot be deleted by design: the orphan is logged for follow-up
            log.error("attachment row failed after upload: %s", path)
            raise AppError(500, "attachment_incomplete", "הקובץ הועלה אך לא נשמר. נסו שוב")

    @router.get("/work-orders/{work_order_id}/attachments")
    async def list_attachments(work_order_id: UUID, p: dict = Depends(page), sb: Supabase = Depends(db)):
        await get_work_order(sb, work_order_id)
        rows = await sb.select("attachments", {**p, "work_order_id": eq(work_order_id), "order": "created_at.desc,id.desc"})
        return {"items": [AttachmentOut.model_validate(r) for r in rows], "limit": int(p["limit"]), "offset": int(p["offset"])}

    @router.get("/attachments/{attachment_id}/url")
    async def attachment_url(attachment_id: UUID, sb: Supabase = Depends(db)):
        rows = await sb.select("attachments", {"id": eq(attachment_id)})  # visible to this user only (RLS)
        if not rows:
            raise NOT_FOUND
        return {"url": await sb.sign(rows[0]["storage_path"], SIGN_SECONDS), "expires_in": SIGN_SECONDS}

    return router
