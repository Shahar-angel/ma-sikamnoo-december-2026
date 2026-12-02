"""One-shot worker for a scheduled task: claims the calendar jobs that are due and writes them to the professionals' Google
calendars, then prints counters. Settings come from the process environment; no env file is read here. Without the Google settings
it prints "not configured" and exits 0. Exit code 1: the settings were refused, the queue was unreachable or a result could not be
recorded. No HTTP route starts it."""
import asyncio
import logging
import sys

import httpx

from app.core.config import Settings
from app.core.errors import AppError
from app.services.calendar_sync import Calendar, run_once
from app.services.google_calendar import Google, Vault
from app.services.supabase import SupabaseFactory


async def run(settings: Settings, transport: httpx.AsyncBaseTransport | None = None,
              google_transport: httpx.AsyncBaseTransport | None = None) -> int:
    if not settings.calendar_enabled:
        print("calendar: not configured")
        return 0
    try:
        async with httpx.AsyncClient(transport=transport, timeout=httpx.Timeout(settings.request_timeout, connect=5.0)) as http, \
                httpx.AsyncClient(transport=google_transport, trust_env=False) as ghttp:
            cal = Calendar(Google(ghttp, settings.google_client_id, settings.google_client_secret, settings.google_redirect_uri),
                           Vault(settings.token_encryption_key))
            counts = await run_once(SupabaseFactory(http, settings), cal)
    except (RuntimeError, ValueError, AppError) as e:
        print("calendar: failed", getattr(e, "code", "settings"))
        return 1
    print("calendar:", " ".join(f"{k}={v}" for k, v in sorted(counts.items())) or "nothing due")
    return 1 if counts["finish_errors"] else 0


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # its INFO lines carry full request URLs
    try:
        settings = Settings.from_env()
    except (RuntimeError, ValueError) as e:
        print("calendar: settings refused:", str(e)[:120] if isinstance(e, RuntimeError) else "invalid value")  # names a setting, never a value
        return 1
    return asyncio.run(run(settings))


if __name__ == "__main__":
    sys.exit(main())
