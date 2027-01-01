from fastapi import APIRouter, Depends

from app.api.deps import db
from app.core.auth import AuthUser, current_user
from app.core.errors import NOT_FOUND
from app.schemas.profile import ProfileIn, ProfileOut
from app.services.missing import profile_missing
from app.services.supabase import Supabase, eq

router = APIRouter(prefix="/profile", tags=["profile"])


def _out(row: dict) -> dict:
    return {**row, "missing": profile_missing(row)}


@router.get("", response_model=ProfileOut)
async def get_profile(user: AuthUser = Depends(current_user), sb: Supabase = Depends(db)):
    rows = await sb.select("profiles", {"id": eq(user.id)})
    if not rows:
        raise NOT_FOUND
    return _out(rows[0])


@router.get("/defaults")
async def defaults(user: AuthUser = Depends(current_user)):
    return {"email": user.email}  # what the form and the card start with; the person approves or changes it


@router.put("", response_model=ProfileOut)
async def put_profile(body: ProfileIn, user: AuthUser = Depends(current_user), sb: Supabase = Depends(db)):
    data = body.model_dump(exclude_none=False)
    for k in ("vat_mode", "diagnosis_enabled", "notifications", "a11y_contact_name", "a11y_contact_phone", "a11y_contact_email"):
        if data[k] is None:  # not sent: leave as is
            del data[k]
    for k in ("website", "owner_email"):
        if k not in body.model_fields_set:  # not sent: leave as is; a sent null clears it
            del data[k]
    rows = await sb.update("profiles", {"id": eq(user.id)}, data)  # no upsert: PATCH first, then INSERT
    # a concurrent first PUT loses the insert race with 409, which is safe to retry
    return _out(rows[0] if rows else await sb.insert("profiles", {"id": str(user.id), **data}))
