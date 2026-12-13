"""One-shot worker for a scheduled task: deletes recordings and photos older than RETENTION_FILES_DAYS from storage and marks them purged.
Does nothing (exit 0) unless RETENTION_FILES_DAYS is a positive number. Settings come from the process environment. Exit code 1: refused settings or a failure."""
import asyncio
import sys

import httpx

from app.core.config import Settings
from app.core.errors import AppError
from app.services.purge import run_once
from app.services.supabase import SupabaseFactory


async def run(settings: Settings, transport: httpx.AsyncBaseTransport | None = None) -> int:
    if settings.retention_files_days <= 0:
        print("purge: off (RETENTION_FILES_DAYS is not set)")
        return 0
    try:
        async with httpx.AsyncClient(transport=transport, timeout=httpx.Timeout(settings.request_timeout, connect=5.0)) as http:
            counts = await run_once(SupabaseFactory(http, settings), settings.retention_files_days)
    except (RuntimeError, AppError) as e:
        print("purge: failed", getattr(e, "code", "settings"))
        return 1
    print("purge:", " ".join(f"{k}={v}" for k, v in sorted(counts.items())))
    return 1 if counts["errors"] else 0


def main() -> int:
    from app.core import logs
    logs.setup()
    try:
        settings = Settings.from_env()
    except (RuntimeError, ValueError) as e:
        print("purge: settings refused:", str(e)[:120] if isinstance(e, RuntimeError) else "invalid value")
        return 1
    return asyncio.run(run(settings))


if __name__ == "__main__":
    sys.exit(main())
