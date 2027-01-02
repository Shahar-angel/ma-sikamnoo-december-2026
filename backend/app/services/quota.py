"""Daily counters kept in Postgres (a redeploy does not reset them, every instance shares them). The in-memory limiters stay in front as the fast layer."""
import logging

from fastapi import Request

from app.core.errors import AppError

log = logging.getLogger("app")


async def daily_quota(request: Request, scope: str, limit: int) -> None:
    """A per-day counter kept in Postgres (usage_hit: atomic, Asia/Jerusalem day).
    If the database cannot be asked (no service key, an outage) the request goes on: the in-memory caps still apply."""
    try:
        ok = await request.app.state.sb.service().rpc("usage_hit", {"p_scope": scope, "p_limit": limit})  # no service key: UNAVAILABLE, handled below
    except AppError:
        log.warning("daily quota not checked (database)")
        return
    if not ok:
        raise AppError(429, "rate_limited", "הגעתם למכסה היומית. נסו שוב מחר, או הקלידו", {"Retry-After": "3600"})
