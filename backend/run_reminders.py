"""One-shot sender for a scheduled task: claims what is due, sends it through the configured sender (simulation, or live),
records the results and prints counters. The settings come from the process environment; no env file is read here.
Exit code 0: the run finished and every result was recorded. 1: the settings were refused, the queue was unreachable or a
result could not be recorded, or the hash key changed. There is no HTTP route that sends."""
import asyncio
import logging
import sys

import httpx

from app.core.config import Settings
from app.core.errors import AppError
from app.services.messaging import get_sender
from app.services.reminders import run_once
from app.services.supabase import SupabaseFactory


async def run(settings: Settings, transport: httpx.AsyncBaseTransport | None = None) -> int:
    try:
        async with httpx.AsyncClient(transport=transport, timeout=httpx.Timeout(settings.request_timeout, connect=5.0), trust_env=False) as http:
            sender = get_sender(settings.messaging, settings, http)
            counts = await run_once(SupabaseFactory(http, settings), sender)
    except (RuntimeError, AppError) as e:
        print("reminders: failed", getattr(e, "code", "settings"))
        return 1
    print("reminders:", " ".join(f"{k}={v}" for k, v in sorted(counts.items())) or "nothing due")
    return 1 if counts["finish_errors"] or counts["key_mismatch"] else 0


def main() -> int:
    from app.core import logs
    logs.setup()
    logging.getLogger("httpx").setLevel(logging.WARNING)  # its INFO lines carry full request URLs
    try:
        settings = Settings.from_env()
    except (RuntimeError, ValueError) as e:
        print("reminders: settings refused:", str(e)[:120] if isinstance(e, RuntimeError) else "invalid value")  # names a setting, never a value
        return 1
    return asyncio.run(run(settings))


if __name__ == "__main__":
    sys.exit(main())
