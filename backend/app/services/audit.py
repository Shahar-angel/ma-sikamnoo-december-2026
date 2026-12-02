"""audit_log writes (service role). Details must never hold tokens, hashes or customer contact data."""
import logging

from app.core.errors import AppError

log = logging.getLogger("app")


async def record(factory, owner_id, work_order_id, actor: str, action: str, details: dict | None = None) -> bool:
    """Never raises: the caller's result stands. A failed write is logged (action only) and reported as False."""
    try:
        await factory.service().insert("audit_log", {"owner_id": str(owner_id), "work_order_id": str(work_order_id) if work_order_id else None,
                                                     "actor": actor, "action": action, "details": details or {}})
        return True
    except AppError:
        log.error("audit write failed: %s", action)
        return False
