"""Agreements, permissions and change requests: drafts by the professional, decisions only through the portal."""
from uuid import UUID

from fastapi import APIRouter, Depends, Request

from app.api.deps import db, get_work_order, page
from app.core.auth import AuthUser, current_user
from app.core.errors import NOT_FOUND, AppError
from app.core.exact import ExactRoute
from app.models.records import Status
from app.schemas.records import (AgreementIn, AgreementOut, ApplyPermission, ChangeIn, ChangeOut, ChangePatch, PermissionIn,
                                 PermissionOut, Submit, UpdateOut)
from app.services import audit
from app.services.permissions import apply_preapproved
from app.services.supabase import Supabase, eq

router = APIRouter(tags=["records"], route_class=ExactRoute)
WO = "/work-orders/{work_order_id}"


async def _list(sb, table, work_order_id, p, order, out):
    await get_work_order(sb, work_order_id)
    rows = await sb.select(table, {**p, "work_order_id": eq(work_order_id), "order": order})
    return {"items": [out.model_validate(r) for r in rows], "limit": int(p["limit"]), "offset": int(p["offset"])}


async def _create(sb, user, table, work_order_id, body):
    await get_work_order(sb, work_order_id)
    return await sb.insert(table, {**body.model_dump(mode="json"), "owner_id": str(user.id),
                                   "work_order_id": str(work_order_id), "status": "draft"})  # always a draft


async def _one(sb, table, id) -> dict:
    rows = await sb.select(table, {"id": eq(id)})
    if not rows:
        raise NOT_FOUND
    return rows[0]


async def _move(request, sb, user, table, id, allowed, to, action, extra=None):
    """Status change conditional on the status we validated; a concurrent change matches nothing (409)."""
    row = await _one(sb, table, id)
    if row["status"] not in allowed:
        raise AppError(409, "invalid_state", "הפעולה אינה אפשרית במצב הנוכחי")
    rows = await sb.update(table, {"id": eq(id), "status": eq(Status(row["status"])), "version": eq(row["version"]), **(extra or {})},
                           {"status": to})
    if not rows:
        raise AppError(409, "status_changed", "מצב הרשומה השתנה. רעננו ונסו שוב")
    await audit.record(request.app.state.sb, user.id, row["work_order_id"], "professional", action,
                       {"id": str(id), "version": row["version"]})
    return rows[0]


async def _submit(request, user, sb, table, id, body, action):
    row = await _move(request, sb, user, table, id, {Status.draft}, "pending", action, {"version": eq(body.version)})
    return row


# agreements
@router.get(WO + "/agreements")
async def list_agreements(work_order_id: UUID, p: dict = Depends(page), sb: Supabase = Depends(db)):
    return await _list(sb, "work_agreements", work_order_id, p, "version.desc", AgreementOut)


@router.post(WO + "/agreements", response_model=AgreementOut, status_code=201)
async def create_agreement(work_order_id: UUID, body: AgreementIn, user: AuthUser = Depends(current_user), sb: Supabase = Depends(db)):
    return await _create(sb, user, "work_agreements", work_order_id, body)  # the version is assigned by the database


@router.post("/agreements/{id}/submit", response_model=AgreementOut)
async def submit_agreement(id: UUID, body: Submit, request: Request, user: AuthUser = Depends(current_user),
                           sb: Supabase = Depends(db)):
    row = await _submit(request, user, sb, "work_agreements", id, body, "agreement_submitted")
    for old in await sb.select("work_agreements", {"work_order_id": eq(UUID(str(row["work_order_id"]))), "status": eq(Status.pending)}):
        if old["id"] != row["id"]:  # M6: exactly one estimate waits for the customer
            try:
                await _move(request, sb, user, "work_agreements", UUID(str(old["id"])), {Status.pending}, "superseded", "agreement_withdrawn")
            except AppError as e:
                if e.status != 409:  # answered in between: the old one no longer waits, and the new one was sent
                    raise
    return row


@router.post("/agreements/{id}/withdraw", response_model=AgreementOut)
async def withdraw_agreement(id: UUID, request: Request, user: AuthUser = Depends(current_user), sb: Supabase = Depends(db)):
    return await _move(request, sb, user, "work_agreements", id, {Status.pending}, "superseded", "agreement_withdrawn")


# permissions
@router.get(WO + "/permissions")
async def list_permissions(work_order_id: UUID, p: dict = Depends(page), sb: Supabase = Depends(db)):
    return await _list(sb, "permissions", work_order_id, p, "created_at.desc,id.desc", PermissionOut)


@router.post(WO + "/permissions", response_model=PermissionOut, status_code=201)
async def create_permission(work_order_id: UUID, body: PermissionIn, user: AuthUser = Depends(current_user), sb: Supabase = Depends(db)):
    return await _create(sb, user, "permissions", work_order_id, body)


@router.post("/permissions/{id}/submit", response_model=PermissionOut)
async def submit_permission(id: UUID, body: Submit, request: Request, user: AuthUser = Depends(current_user),
                            sb: Supabase = Depends(db)):
    return await _submit(request, user, sb, "permissions", id, body, "permission_submitted")


@router.post("/permissions/{id}/revoke", response_model=PermissionOut)
async def revoke_permission(id: UUID, request: Request, user: AuthUser = Depends(current_user), sb: Supabase = Depends(db)):
    return await _move(request, sb, user, "permissions", id, {Status.draft, Status.pending, Status.approved}, "revoked", "permission_revoked")


# changes
@router.get(WO + "/changes")
async def list_changes(work_order_id: UUID, p: dict = Depends(page), sb: Supabase = Depends(db)):
    return await _list(sb, "change_requests", work_order_id, p, "created_at.desc,id.desc", ChangeOut)


@router.post(WO + "/changes", response_model=ChangeOut, status_code=201)
async def create_change(work_order_id: UUID, body: ChangeIn, user: AuthUser = Depends(current_user), sb: Supabase = Depends(db)):
    return await _create(sb, user, "change_requests", work_order_id, body)


@router.patch("/changes/{id}", response_model=ChangeOut)
async def patch_change(id: UUID, body: ChangePatch, sb: Supabase = Depends(db)):
    row = await _one(sb, "change_requests", id)
    if row["status"] not in (Status.draft, Status.pending):
        raise AppError(409, "invalid_state", "בקשה שהוכרעה אינה ניתנת לעריכה. יש ליצור בקשה חדשה")
    # an edit makes a new version (database) and returns the request to draft; conditional on what we read
    rows = await sb.update("change_requests", {"id": eq(id), "version": eq(row["version"]), "status": eq(Status(row["status"]))}, body.changes())
    if not rows:
        raise AppError(409, "status_changed", "הבקשה השתנתה. רעננו ונסו שוב")
    return rows[0]


@router.post("/changes/{id}/submit", response_model=ChangeOut)
async def submit_change(id: UUID, body: Submit, request: Request, user: AuthUser = Depends(current_user),
                        sb: Supabase = Depends(db)):
    return await _submit(request, user, sb, "change_requests", id, body, "change_submitted")


@router.post("/changes/{id}/cancel", response_model=ChangeOut)
async def cancel_change(id: UUID, request: Request, user: AuthUser = Depends(current_user), sb: Supabase = Depends(db)):
    return await _move(request, sb, user, "change_requests", id, {Status.draft, Status.pending}, "cancelled", "change_cancelled")


@router.get(WO + "/updates")
async def list_updates(work_order_id: UUID, p: dict = Depends(page), sb: Supabase = Depends(db)):
    return await _list(sb, "customer_updates", work_order_id, p, "created_at.desc,id.desc", UpdateOut)


@router.post("/changes/{id}/apply-permission")
async def apply_permission(id: UUID, body: ApplyPermission, request: Request, user: AuthUser = Depends(current_user), sb: Supabase = Depends(db)):
    applied = await apply_preapproved(request.app.state.sb, sb, user.id, id, body.permission_id, body.version)
    return {"applied": applied}
