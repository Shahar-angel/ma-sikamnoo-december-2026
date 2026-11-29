import logging
import uuid
from uuid import UUID

from fastapi import APIRouter, Depends, Form, UploadFile

from app.api.deps import db, get_work_order
from app.core.auth import AuthUser, current_user
from app.core.errors import NOT_FOUND, AppError
from app.services import files
from app.services.supabase import Supabase, eq

log = logging.getLogger("app")
router = APIRouter(tags=["attachments"])
SIGN_SECONDS = 120
CHUNK = 64 * 1024


@router.post("/work-orders/{work_order_id}/attachments", status_code=201, max_body_size=files.MAX_REQUEST)
async def upload(work_order_id: UUID, file: UploadFile, event_id: UUID | None = Form(None),
                 user: AuthUser = Depends(current_user), sb: Supabase = Depends(db)):
    await get_work_order(sb, work_order_id)
    if event_id and not await sb.select("work_events", {"id": eq(event_id), "work_order_id": eq(work_order_id)}):
        raise AppError(422, "invalid_reference", "האירוע אינו שייך לעבודה זו")
    if (file.size or 0) > files.MAX_FILE:
        raise AppError(413, "payload_too_large", "הקובץ גדול מדי")
    found = files.detect(await file.read(32))
    if not found:  # the declared content type is ignored on purpose
        raise AppError(415, "unsupported_file_type", "סוג הקובץ אינו נתמך")
    mime, ext = found
    await file.seek(0)
    path = f"{user.id}/{work_order_id}/{uuid.uuid4()}.{ext}"  # the file name never enters the path

    async def chunks():
        while c := await file.read(CHUNK):
            yield c

    await sb.upload(path, mime, file.size, chunks())  # the user's JWT; insert only, no upsert
    try:
        return await sb.insert("attachments", {
            "owner_id": str(user.id), "work_order_id": str(work_order_id), "event_id": str(event_id) if event_id else None,
            "file_name": files.clean_name(file.filename), "file_type": mime, "storage_path": path})
    except AppError:
        # objects cannot be deleted by design: the orphan is logged for follow-up
        log.error("attachment row failed after upload: %s", path)
        raise AppError(500, "attachment_incomplete", "הקובץ הועלה אך לא נשמר. נסו שוב")


@router.get("/attachments/{attachment_id}/url")
async def attachment_url(attachment_id: UUID, sb: Supabase = Depends(db)):
    rows = await sb.select("attachments", {"id": eq(attachment_id)})  # visible to this user only (RLS)
    if not rows:
        raise NOT_FOUND
    return {"url": await sb.sign(rows[0]["storage_path"], SIGN_SECONDS), "expires_in": SIGN_SECONDS}
