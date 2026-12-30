"""Daily counters kept in Postgres (a redeploy does not reset them, every instance shares them). The in-memory limiters stay in front as the fast layer."""
import logging

from fastapi import Request

from app.core.errors import AppError

log = logging.getLogger("app")

NO_COUNTER = AppError(503, "live_busy", "אי אפשר לפתוח שיחה כרגע. אפשר להקליט או להקליד")


async def daily_quota(request: Request, scope: str, limit: int, strict: bool = False) -> None:
    """A per-day counter kept in Postgres (usage_hit: atomic, Asia/Jerusalem day).
    If the database cannot be asked (no service key, an outage) the request goes on: the in-memory caps still apply."""
    try:
        ok = await request.app.state.sb.service().rpc("usage_hit", {"p_scope": scope, "p_limit": limit})  # no service key: UNAVAILABLE, handled below
    except AppError:
        log.warning("daily quota not checked (database)")
        if strict:
            raise NO_COUNTER from None
        return
    if not ok:
        raise AppError(429, "rate_limited", "הגעתם למכסה היומית. נסו שוב מחר, או הקלידו", {"Retry-After": "3600"})


async def voice_seconds(request: Request, user_id: str, add: int, strict: bool = False) -> int:
    """This month's voice seconds of a professional, after adding `add` (negative gives back). Like daily_quota, an unreachable counter
    does not block: the per-day caps in memory still apply.
    strict (the paid voice route): no counter, no spending."""
    try:
        return await request.app.state.sb.service().rpc_int("voice_seconds", {"p_owner": user_id, "p_add": add})
    except AppError:
        log.warning("voice minutes not counted (database)")
        if strict:
            raise NO_COUNTER from None
        return 0
