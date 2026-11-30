from uuid import UUID

from fastapi import APIRouter, Depends

from app.api.deps import db, get_work_order, page
from app.core.auth import AuthUser, current_user
from app.schemas.records import EventIn, EventOut
from app.services.supabase import Supabase, eq

router = APIRouter(prefix="/work-orders/{work_order_id}/events", tags=["events"])


@router.get("")
async def list_events(work_order_id: UUID, p: dict = Depends(page), sb: Supabase = Depends(db)):
    await get_work_order(sb, work_order_id)
    rows = await sb.select("work_events", {**p, "work_order_id": eq(work_order_id), "order": "created_at.asc,id.asc"})
    return {"items": [EventOut.model_validate(r) for r in rows], "limit": int(p["limit"]), "offset": int(p["offset"])}


@router.post("", response_model=EventOut, status_code=201)
async def create_event(work_order_id: UUID, body: EventIn, user: AuthUser = Depends(current_user), sb: Supabase = Depends(db)):
    await get_work_order(sb, work_order_id)
    # owner and author come from the JWT; a correction of another job's event fails the composite foreign key (422)
    return await sb.insert("work_events", {**body.model_dump(mode="json"), "owner_id": str(user.id),
                                           "work_order_id": str(work_order_id), "created_by": str(user.id)})
