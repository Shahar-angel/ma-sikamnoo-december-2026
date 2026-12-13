"""Storage purge (G-03): recordings and photos older than RETENTION_FILES_DAYS are deleted from storage and their rows marked purged_at (the rows stay: nothing is deleted
from the tables, and a PDF is never purged). OFF unless the setting is a positive number: the owner has not yet decided the period."""
import logging
from datetime import datetime, timedelta, timezone
from uuid import UUID

from app.core.errors import AppError
from app.services import audit
from app.services.supabase import IS_NULL, eq, lt

log = logging.getLogger("app")
KINDS = "in.(audio/wav,audio/ogg,audio/webm,audio/mp4,audio/mpeg,image/jpeg,image/png,image/webp)"
BATCH = 200


async def run_once(factory, days: int) -> dict:
    if days <= 0:
        return {"off": 1}
    sv = factory.service()
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    rows = await sv.select("attachments", {"purged_at": IS_NULL, "file_type": KINDS, "and": f"(created_at.{lt(cutoff)})", "order": "created_at.asc,id.asc", "limit": str(BATCH)})
    counts = {"purged": 0, "errors": 0}
    for r in rows:
        try:
            await sv.remove(r["storage_path"])
            await sv.update("attachments", {"id": eq(UUID(r["id"]))}, {"purged_at": datetime.now(timezone.utc).isoformat()})
            await audit.record(factory, r["owner_id"], r["work_order_id"], "system", "file_purged", {"attachment_id": r["id"], "days": days})
            counts["purged"] += 1
        except AppError:
            counts["errors"] += 1
            log.error("purge failed for one file")  # the path holds ids only, but nothing is logged beyond the fact
    return counts
