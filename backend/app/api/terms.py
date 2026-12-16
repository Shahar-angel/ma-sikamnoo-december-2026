"""The professional's acceptance of the terms and the privacy notice (G-02). The screens do not open until the current version is accepted; the time is the database's.
The version is a server constant: raise it when the text of the privacy page changes materially, and everyone is asked again."""
from fastapi import APIRouter, Depends

from app.api.deps import db
from app.core.auth import AuthUser, current_user
from app.core.errors import AppError
from app.schemas.base import In
from app.services.supabase import Supabase, eq

router = APIRouter(prefix="/terms", tags=["terms"])
VERSION = "2026-12-13"


class AcceptIn(In):
    version: str


async def _row(sb: Supabase, user: AuthUser) -> dict | None:
    rows = await sb.select("terms_acceptances", {"owner_id": eq(user.id), "version": f"eq.{VERSION}"})  # VERSION is a constant of this file
    return rows[0] if rows else None


@router.get("")
async def get_terms(user: AuthUser = Depends(current_user), sb: Supabase = Depends(db)):
    row = await _row(sb, user)
    return {"version": VERSION, "accepted": row is not None, "accepted_at": row["accepted_at"] if row else None}


@router.post("")
async def accept(body: AcceptIn, user: AuthUser = Depends(current_user), sb: Supabase = Depends(db)):
    """Only the current version can be accepted (an old page cannot record an old text as the one agreed to)."""
    if body.version != VERSION:
        raise AppError(409, "stale_version", "נוסח הפרטיות התעדכן. רעננו את הדף")
    await sb.rpc("accept_terms", {"p_version": VERSION})
    return await get_terms(user, sb)
