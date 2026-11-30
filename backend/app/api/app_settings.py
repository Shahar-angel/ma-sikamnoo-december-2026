"""Read-only app settings for the professional (RLS: any signed-in user). Only the operator changes them, in the database."""
from fastapi import APIRouter, Depends

from app.api.deps import db
from app.core.errors import UNAVAILABLE
from app.services.summary import CENT, d
from app.services.supabase import Supabase

router = APIRouter(tags=["settings"])


@router.get("/settings/vat")
async def vat_rate(sb: Supabase = Depends(db)):
    rows = await sb.select("app_settings", {"select": "vat_rate"})
    if not rows:
        raise UNAVAILABLE
    return {"vat_rate": str(d(rows[0]["vat_rate"]).quantize(CENT))}
