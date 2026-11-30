from uuid import UUID

from fastapi import APIRouter, Depends

from app.api.deps import db, page
from app.core.auth import AuthUser, current_user
from app.core.errors import NOT_FOUND
from app.schemas.customer import CustomerIn, CustomerOut, CustomerPatch
from app.services.supabase import Supabase, eq

router = APIRouter(prefix="/customers", tags=["customers"])


@router.get("")
async def list_customers(p: dict = Depends(page), sb: Supabase = Depends(db)):
    rows = await sb.select("customers", {**p, "order": "created_at.desc,id.desc"})
    return {"items": [CustomerOut.model_validate(r) for r in rows], "limit": int(p["limit"]), "offset": int(p["offset"])}


@router.post("", response_model=CustomerOut, status_code=201)
async def create_customer(body: CustomerIn, user: AuthUser = Depends(current_user), sb: Supabase = Depends(db)):
    return await sb.insert("customers", {**body.model_dump(), "owner_id": str(user.id)})  # owner always from the JWT


@router.get("/{customer_id}", response_model=CustomerOut)
async def get_customer(customer_id: UUID, sb: Supabase = Depends(db)):
    rows = await sb.select("customers", {"id": eq(customer_id)})
    if not rows:
        raise NOT_FOUND
    return rows[0]


@router.patch("/{customer_id}", response_model=CustomerOut)
async def patch_customer(customer_id: UUID, body: CustomerPatch, sb: Supabase = Depends(db)):
    rows = await sb.update("customers", {"id": eq(customer_id)}, body.changes())
    if not rows:
        raise NOT_FOUND
    return rows[0]
