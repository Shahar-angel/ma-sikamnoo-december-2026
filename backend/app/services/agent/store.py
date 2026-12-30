"""The agent's open items: ai_tasks rows (task_type "agent"), the user's own through RLS. An item is one proposal and what is still missing in it.
No transcript is kept: only the fields that were collected. Status: needs_clarification (something missing), completed (ready for approval),
confirmed (done), dismissed (dropped by the professional). rev grows with every change: an approval names the rev it saw."""
from datetime import datetime, timedelta, timezone
from uuid import UUID

from app.core.errors import NOT_FOUND, AppError
from app.models.ai import AiStatus
from app.services.supabase import Supabase, eq

TTL = timedelta(days=7)
MAX_OPEN = 20
OPEN = ("needs_clarification", "completed")


def _expiry() -> str:
    return (datetime.now(timezone.utc) + TTL).isoformat()


async def open_items(sb: Supabase, user_id: str) -> list[dict]:
    rows = await sb.select("ai_tasks", {"owner_id": eq(UUID(user_id)), "task_type": "eq.agent", "status": "in.(needs_clarification,completed)",
                                        "order": "created_at.asc", "limit": str(MAX_OPEN * 2)})
    now = datetime.now(timezone.utc)
    live = []
    for r in rows:
        if r["result"] and r.get("expires_at") and datetime.fromisoformat(r["expires_at"]) <= now:
            await change(sb, r, "dismissed")  # shortcut: blanked when the list is next read; a scheduled purge if that is not enough
        elif r["result"]:
            live.append(r)
    return live


async def get(sb: Supabase, item_id: UUID) -> dict:
    rows = await sb.select("ai_tasks", {"id": eq(item_id), "task_type": "eq.agent"})
    if not rows or not rows[0]["result"]:
        raise NOT_FOUND
    return rows[0]


async def create(sb: Supabase, user_id: str, result: dict, status: str) -> dict:
    if len(await open_items(sb, user_id)) >= MAX_OPEN:
        raise AppError(409, "too_many_items", "יש הרבה נושאים פתוחים. סיימו או בטלו אחד ונמשיך")
    return await sb.insert("ai_tasks", {"owner_id": user_id, "task_type": "agent", "input_reference": "agent", "result": result,
                                        "status": status, "expires_at": _expiry()})


async def change(sb: Supabase, row: dict, status: str, result: dict | None = None) -> dict | None:
    """Conditional on the rev and the status that were read: None = it changed meanwhile."""
    patch = {"status": status, "rev": row["rev"] + 1, "expires_at": _expiry()}
    if status == "dismissed":  # what was collected is not kept; the action's name is enough to answer a repeated request
        result = {"action": row["result"]["action"], "title": "נושא שבוטל", "fields": {}, "missing": [], "sensitive": False, "page": None}
    if result is not None:
        patch["result"] = result
    rows = await sb.update("ai_tasks", {"id": eq(UUID(row["id"])), "rev": eq(row["rev"]), "status": eq(AiStatus(row["status"]))}, patch)
    return rows[0] if rows else None
