"""Customer portal and portal links. The only place (with permissions and audit) that uses the service role.
Every query is filtered by the token's work_order_id AND owner_id; output is built field by field."""
import hashlib
import json
import logging
import re
import secrets
from datetime import datetime, timedelta, timezone
from uuid import UUID

from app.core.errors import NOT_FOUND, UNAVAILABLE, AppError
from app.core.ratelimit import client_ip
from app.models.records import AppointmentStatus as AS, EventType, Kind, SourceType, Status, Visibility
from app.models.work_order import WorkOrderStatus
from app.services import audit, ics, push
from app.services.messaging import normalize_phone
from app.services.bill import build as build_bill, money as _money, opt as _opt
from app.services.summary import summarize
from app.services.supabase import IS_NULL, NOT_NULL, Supabase, any_ids, any_of, eq

log = logging.getLogger("app")
TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{43}$")  # token_urlsafe(32)
SIGN_SECONDS = 120
AFTER_DONE_DAYS = 14  # a link stops this long after the job is finished (it still opens the final bill until then)
MAX_LIVE_LINKS = 5  # per job: an earlier message still opens, but a forwarded or forgotten one does not stay alive for ever
USED_EVERY = timedelta(minutes=1)  # last_used_at is written at most this often per link
APP_DAYS = 30  # a job saved on the customer's phone: this long from the last use while the job is open
MAX_APP_TOKENS = 5  # per job, counted apart from the links and from the tokens the members got
# the full sync (docs/CUSTOMER_SYNC.md): an invite in the first message, a member per joined phone, one app token per member and job
MEMBER_DAYS = 90  # from the last use
MAX_MEMBERS = 5  # per customer card, a further join is refused
MAX_INVITES = 5  # per customer card
INVITE_AGAIN = timedelta(minutes=10)  # the professional pressed send again before anyone opened the first invite
INVITE_AFTER_JOIN = timedelta(hours=24)  # a used invite stays this long: an iPhone opens it again, a message forwarded later opens nothing
SYNC_MAX = 100
SHOWN = {  # statuses the customer sees; draft, cancelled, superseded and revoked stay hidden
    Kind.agreement: {Status.pending, Status.approved, Status.rejected},
    Kind.permission: {Status.pending, Status.approved, Status.rejected},
    Kind.change_request: {Status.pending, Status.approved, Status.rejected, Status.pre_approved},
}
FK = {Kind.agreement: "agreement_id", Kind.permission: "permission_id", Kind.change_request: "change_request_id"}


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


# ---- links (the route has already verified ownership with the user's JWT) ----

async def _revoke(sv: Supabase, owner_id: UUID, wo_id: UUID) -> list[dict]:
    return await sv.update("portal_tokens", {"work_order_id": eq(wo_id), "owner_id": eq(owner_id), "revoked_at": IS_NULL},
                           {"revoked_at": datetime.now(timezone.utc).isoformat()})


async def create_link(factory, settings, owner_id: UUID, wo_id: UUID) -> dict:
    if not settings.portal_base_url:
        raise UNAVAILABLE
    sv = factory.service()
    token = secrets.token_urlsafe(32)  # earlier links stay: an old message opens the page as it is now (a changed request cannot be approved from a stale view)
    days = settings.portal_token_days
    wo = await sv.select("work_orders", {"id": eq(wo_id), "owner_id": eq(owner_id)})
    if wo and wo[0]["status"] in (WorkOrderStatus.completed, WorkOrderStatus.closed):
        days = min(days, AFTER_DONE_DAYS)
    expires = datetime.now(timezone.utc) + timedelta(days=days)
    await sv.insert("portal_tokens", {"owner_id": str(owner_id), "work_order_id": str(wo_id),
                                      "token_hash": hash_token(token), "expires_at": expires.isoformat()})
    await _cap(sv, owner_id, wo_id, "link", MAX_LIVE_LINKS)
    await audit.record(factory, owner_id, wo_id, "professional", "portal_link_created")
    return {"url": f"{settings.portal_base_url}/portal.html#{token}", "expires_at": expires}


async def _cap(sv: Supabase, owner_id: UUID, wo_id: UUID, kind: str, keep: int) -> None:
    """Only the newest `keep` tokens of this kind stay alive for the job."""
    live = await sv.select("portal_tokens", {"work_order_id": eq(wo_id), "owner_id": eq(owner_id), "kind": f"eq.{kind}", "revoked_at": IS_NULL,
                                             "member_id": IS_NULL, "order": "created_at.desc,id.desc"})  # a member's token is bounded by the members, so phones never count each other out
    for old in live[keep:]:
        await sv.update("portal_tokens", {"id": eq(UUID(old["id"]))}, {"revoked_at": datetime.now(timezone.utc).isoformat()})


async def cap_links(factory, owner_id: UUID, wo_id: UUID) -> None:
    """The job is finished: its live links stop in AFTER_DONE_DAYS at the latest. Never fails the completion itself."""
    try:
        sv = factory.service()
        cap = datetime.now(timezone.utc) + timedelta(days=AFTER_DONE_DAYS)
        for t in await sv.select("portal_tokens", {"work_order_id": eq(wo_id), "owner_id": eq(owner_id), "revoked_at": IS_NULL}):
            if datetime.fromisoformat(t["expires_at"]) > cap:
                await sv.update("portal_tokens", {"id": eq(UUID(t["id"]))}, {"expires_at": cap.isoformat()})
    except AppError:
        log.warning("portal links not shortened after completion")


async def revoke_links(factory, owner_id: UUID, wo_id: UUID) -> int:
    sv = factory.service()
    n = len(await _revoke(sv, owner_id, wo_id))
    wo = await sv.select("work_orders", {"id": eq(wo_id), "owner_id": eq(owner_id)})
    if wo:  # an invitation in an earlier message would open what is sent next
        _, group = await phone_group(sv, owner_id, UUID(wo[0]["customer_id"]))
        await sv.update("portal_tokens", {"owner_id": eq(owner_id), "customer_id": any_ids(group), "kind": "eq.invite", "revoked_at": IS_NULL},
                        {"revoked_at": datetime.now(timezone.utc).isoformat()})
    await audit.record(factory, owner_id, wo_id, "professional", "portal_link_revoked", {"count": n})
    return n


# ---- portal side ----

async def resolve(request, kinds: tuple[str, ...] = ("link", "app")) -> tuple[Supabase, dict]:
    """Rate limits first, then format, then the database. Every failure is the same 404, a token of another kind included."""
    st = request.app.state
    st.portal_limiter.hit("ip:" + client_ip(request))
    token = request.headers.get("x-portal-token", "")
    if not TOKEN_RE.fullmatch(token):
        raise NOT_FOUND
    h = hash_token(token)
    st.token_limiter.hit("tok:" + h)
    sv = st.sb.service()
    rows = await sv.select("portal_tokens", {"token_hash": f"eq.{h}"})  # h is a local sha256 hex digest
    try:
        t = rows[0]
        ok = t["revoked_at"] is None and datetime.fromisoformat(t["expires_at"]) > datetime.now(timezone.utc) and t.get("kind", "link") in kinds
    except (IndexError, KeyError, TypeError, ValueError):
        ok = False
    if not ok:
        raise NOT_FOUND
    seen = t.get("last_used_at")
    if seen is None or datetime.now(timezone.utc) - datetime.fromisoformat(seen) >= USED_EVERY:
        try:
            await sv.update("portal_tokens", {"id": eq(UUID(t["id"]))}, {"last_used_at": datetime.now(timezone.utc).isoformat()})
        except AppError:
            pass  # a bookkeeping column: never fails the customer's request
    if t.get("kind") in ("app", "member"):
        await _extend(sv, t)
    return sv, t


async def _extend(sv: Supabase, t: dict) -> None:
    """A saved job in use stays for APP_DAYS more, written at most once a day, and only while the job is open: a finished job keeps the end
    that cap_links gave it. A member stays MEMBER_DAYS from its last use. Conditional on the end that was read, so a completion in between is not undone."""
    now = datetime.now(timezone.utc)
    member = t.get("kind") == "member"
    days = MEMBER_DAYS if member else APP_DAYS
    if datetime.fromisoformat(t["expires_at"]) - now >= timedelta(days=days - 1):
        return
    try:
        if not member:
            wo = await sv.select("work_orders", _wo(t))
            if not wo or wo[0]["status"] not in OPEN_WO:
                return
        until = (now + timedelta(days=days)).isoformat()
        if await sv.update("portal_tokens", {"id": eq(UUID(t["id"])), "expires_at": f"eq.{t['expires_at']}", "revoked_at": IS_NULL}, {"expires_at": until}):
            t["expires_at"] = until
    except AppError:
        pass  # it keeps its current end


def _wo(t: dict) -> dict:
    return {"id": eq(UUID(t["work_order_id"])), "owner_id": eq(UUID(t["owner_id"]))}


def _scope(t: dict) -> dict:
    return {"work_order_id": eq(UUID(t["work_order_id"])), "owner_id": eq(UUID(t["owner_id"]))}


async def _load(sv: Supabase, t: dict) -> dict:
    s = _scope(t)
    wo = await sv.select("work_orders", {"id": s["work_order_id"], "owner_id": s["owner_id"]})
    if not wo:
        raise NOT_FOUND
    cust = await sv.select("customers", {"id": eq(UUID(wo[0]["customer_id"])), "owner_id": s["owner_id"]})
    if not cust:
        raise NOT_FOUND
    v = {"wo": wo[0], "customer": cust[0]}
    # only the statuses the customer sees (they include every status the agreed total counts), paged until exhausted
    for key, table, kind in (("agreements", "work_agreements", Kind.agreement), ("permissions", "permissions", Kind.permission),
                             ("changes", "change_requests", Kind.change_request)):
        v[key] = await sv.select_all(table, {**s, "status": any_of(SHOWN[kind]), "order": "created_at.asc,id.asc"})
    # agreement-linked permissions in every status (revoked ones carry usage) and the customer's updates
    v["linked"] = await sv.select_all("permissions", {**s, "agreement_id": NOT_NULL, "order": "created_at.asc,id.asc"})
    v["updates"] = await sv.select_all("customer_updates", {**s, "order": "created_at.asc,id.asc"})
    v["attachments"] = await sv.select_all("attachments", {**s, "order": "created_at.asc,id.asc"})
    v["events"] = await sv.select_all("work_events", {**s, "visibility": eq(Visibility.customer), "order": "created_at.asc,id.asc"})
    return v


def _breakdown(r: dict) -> dict:
    """Every line and every derived figure: the view hash covers all of it."""
    items = r.get("items")
    return {"items": None if items is None else [{"kind": i["kind"], "description": i["description"], "amount": _opt(i["amount"])} for i in items],
            "net_amount": _opt(r.get("net_amount")), "add_vat": bool(r.get("add_vat")), "subtotal": _opt(r.get("subtotal")),
            "vat_rate": _opt(r.get("vat_rate")), "vat_amount": _opt(r.get("vat_amount"))}


def _content(kind: Kind, r: dict) -> dict:
    if kind == Kind.agreement:
        return {"terms": r["terms"], "total_amount": _money(r["total_amount"]), "currency": r["currency"], "version": r["version"],
                **_breakdown(r), "is_estimate": bool(r.get("is_estimate")), "has_unknown": bool(r.get("has_unknown")),
                "overrun_cap": _opt(r.get("overrun_cap"))}
    if kind == Kind.permission:
        return {"permitted_scope": r["permitted_scope"], "maximum_amount": _money(r["maximum_amount"]),
                "conditions": r["conditions"], "valid_until": r["valid_until"], "version": r["version"]}
    return {"description": r["description"], "additional_amount": _money(r["additional_amount"]),
            "additional_time": r["additional_time"], "version": r["version"], **_breakdown(r)}


def _agreed(v: dict) -> str:
    approved = next((a for a in v["agreements"] if a["status"] == Status.approved), None)
    return _money(summarize(approved, v["changes"], [])["agreed_total"])


def shown(v: dict) -> dict:
    """What the customer saw besides the item itself; also what the hash covers. The database verifies it."""
    w, c = v["wo"], v["customer"]
    return {"work_order": {k: w[k] for k in ("title", "description", "address")},
            "customer": {k: c[k] for k in ("full_name", "phone", "address")}, "agreed_total": _agreed(v)}


def view_hash(kind: Kind, r: dict, v: dict) -> str:
    """sha256 over canonical JSON of everything the customer saw for this item."""
    seen = {"type": kind.value, "id": r["id"], "content": _content(kind, r), **shown(v)}
    return hashlib.sha256(json.dumps(seen, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()


def _items(kind: Kind, rows: list[dict], v: dict) -> list[dict]:
    out = []
    for r in rows:
        if r["status"] not in SHOWN[kind]:
            continue
        pending = r["status"] == Status.pending
        out.append({"id": r["id"], **_content(kind, r), "status": r["status"], "awaiting_decision": pending,
                    **({"view_hash": view_hash(kind, r, v)} if pending else {})})
    return out


def _revised(items: list[dict]) -> list[dict]:
    """An estimate that follows one the customer rejected is "הצעת מחיר מעודכנת" (display only: it is not in the view hash)."""
    rejected = False
    for a in items:
        a["revised"] = rejected
        rejected = rejected or a["status"] == Status.rejected
    return items


def _events(v: dict) -> list[dict]:
    return [{"event_type": e["event_type"], "description": e["description"], "created_at": e["created_at"],
             "author": ("professional" if e["created_by"] is not None else
                        ("professional" if e["source_type"] == "professional_confirmed" else "customer") if e["event_type"] == EventType.appointment else
                        "customer" if e["event_type"] == EventType.customer_communication else "system")}  # a question asked in the portal
            for e in v["events"]]


def _files(v: dict) -> list[dict]:
    seen = {e["id"] for e in v["events"]}  # only files attached to an event the customer can see
    return [{"id": a["id"], "file_name": a["file_name"], "file_type": a["file_type"], "created_at": a["created_at"]}
            for a in v["attachments"] if a["event_id"] in seen]


def _overrun(v: dict) -> dict | None:
    """The agreed overrun, cumulative as in the database (summarize counts every agreement-linked permission)."""
    p = next(iter(summarize(None, v["changes"], v["linked"])["permissions"]), None)
    return None if p is None else {k: _money(p[k]) for k in ("maximum", "used", "remaining")}


def _updates(v: dict) -> list[dict]:
    by_id = {c["id"]: c for c in v["changes"]}
    return [{"id": u["id"], "description": c["description"], "amount": _money(c["additional_amount"]), "created_at": u["created_at"],
             "seen": u["seen_at"] is not None, "question": u["question"]}
            for u in v["updates"] if (c := by_id.get(u["change_request_id"]))]


# ---- appointments: the customer answers the version and the figures that were shown ----
OPEN_WO = {WorkOrderStatus.open, WorkOrderStatus.awaiting_customer_approval, WorkOrderStatus.awaiting_action, WorkOrderStatus.in_progress}
ACTIONS = {AS.proposed: ("confirm", "decline")}  # approve or decline only; one answer per version: then the visit is information only (a new proposal is a new version)
# 410, not 409: a page opened before this version shows the server's words for it
NO_OTHER_TIME = AppError(410, "not_offered", "אפשר רק לאשר או לא לאשר את המועד. רעננו את הדף")
NO_QUESTIONS = AppError(410, "not_offered", "אי אפשר לשלוח שאלה מהדף. אפשר להתקשר לבעל המקצוע")
RESULT = {"confirm": AS.confirmed, "decline": AS.declined}


def _t(v) -> str:
    """One timestamp format for the hash and the output, whatever form the database returned."""
    return ics.ts(v).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _appt_content(r: dict) -> dict:
    fee = None if r["fee_total"] is None else {"net_amount": _opt(r["net_amount"]), "vat_rate": _opt(r["vat_rate"]), "total": _opt(r["fee_total"])}
    return {"kind": r["kind"], "starts_at": _t(r["starts_at"]), "duration_minutes": r["duration_minutes"], "location": r["location"],
            "fee": fee, "version": r["version"], "status": r["status"]}  # never the note: it is the professional's own


def _actions(r: dict, wo: dict) -> tuple[str, ...]:
    """What the customer can still do: never after the start, never on a finished work order."""
    if wo["status"] not in OPEN_WO or ics.ts(r["starts_at"]) <= datetime.now(timezone.utc):
        return ()
    return ACTIONS.get(r["status"], ())


def appt_hash(r: dict, wo: dict, customer: dict) -> str:
    seen = {"type": "appointment", "id": r["id"], "content": _appt_content(r),
            "work_order": {"title": wo["title"], "address": wo["address"]}, "customer": {"full_name": customer["full_name"]}}
    return hashlib.sha256(json.dumps(seen, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()


async def _appt_context(sv: Supabase, t: dict) -> tuple[dict, dict, dict]:
    s = _scope(t)
    wo = await sv.select("work_orders", {"id": s["work_order_id"], "owner_id": s["owner_id"]})
    cust = await sv.select("customers", {"id": eq(UUID(wo[0]["customer_id"])), "owner_id": s["owner_id"]}) if wo else []
    prof = await sv.select("profiles", {"id": eq(UUID(t["owner_id"]))})
    if not wo or not cust or not prof:
        raise NOT_FOUND
    return wo[0], cust[0], prof[0]


def _appointments(rows: list[dict], wo: dict, customer: dict) -> list[dict]:
    out = []
    for r in rows:
        actions = _actions(r, wo)
        out.append({"id": r["id"], **_appt_content(r), "requested_starts_at": None if r["requested_starts_at"] is None else _t(r["requested_starts_at"]),
                    "response_note": r["response_note"], "awaiting_response": bool(actions), "actions": list(actions),
                    **({"view_hash": appt_hash(r, wo, customer)} if actions else {})})
    return out


# ---- the one request: everything that waits for the customer on this job is answered together, once ----
PART = {"agreement": ("agreements", Kind.agreement), "permission": ("permissions", Kind.permission), "change_request": ("changes", Kind.change_request)}


def _waiting(v: dict, appts: list[dict]) -> list[tuple[str, dict]]:
    """What waits right now, in the order it is shown: visits, the (newest) estimate, permissions, additions. answer_request() in the database
    works out the same set and refuses anything else."""
    now = datetime.now(timezone.utc)
    pending = lambda key: [r for r in v[key] if r["status"] == Status.pending]
    visits = [a for a in appts if a["status"] == AS.proposed] if v["wo"]["status"] in OPEN_WO else []
    agreement = sorted(pending("agreements"), key=lambda r: r["version"])[-1:]
    permissions = [p for p in pending("permissions") if not p["valid_until"] or ics.ts(p["valid_until"]) >= now]
    return ([("appointment", a) for a in visits] + [("agreement", a) for a in agreement] +
            [("permission", p) for p in permissions] + [("change_request", c) for c in pending("changes")])


def _request(v: dict, appts: list[dict]) -> dict | None:
    """One hash over the exact parts: ids, versions and everything shown of each. A visit whose time passed cannot be answered."""
    waiting = _waiting(v, appts)
    if not waiting:
        return None
    seen = [[kind, appt_hash(r, v["wo"], v["customer"]) if kind == "appointment" else view_hash(PART[kind][1], r, v)] for kind, r in waiting]
    return {"parts": [{"type": k, "id": r["id"], "version": r["version"]} for k, r in waiting],
            "hash": hashlib.sha256(json.dumps(seen, separators=(",", ":")).encode()).hexdigest(),
            "expired": any(k == "appointment" and ics.ts(r["starts_at"]) <= datetime.now(timezone.utc) for k, r in waiting),
            # a diagnosis visit without an estimate yet is the usual case: said in one line, never shown as something missing
            "estimate_after_diagnosis": any(k == "appointment" and r["kind"] == "diagnosis" for k, r in waiting)
                                        and not any(a["status"] in (Status.pending, Status.approved) for a in v["agreements"])}


async def _appt_rows(sb: Supabase, t: dict) -> list[dict]:
    return await sb.select_all("appointments", {**_scope(t), "order": "starts_at.asc,id.asc"})


async def request_for_owner(sb: Supabase, owner_id: UUID, wo_id: UUID) -> dict:
    """The same request for the professional's side (user's JWT, RLS): the WhatsApp message is built from it, so it says what the page says."""
    v = await _load(sb, {"owner_id": str(owner_id), "work_order_id": str(wo_id)})
    appts = await _appt_rows(sb, {"owner_id": str(owner_id), "work_order_id": str(wo_id)})
    req = _request(v, appts)
    parts = []
    revised = {a["id"]: a["revised"] for a in _revised(_items(Kind.agreement, v["agreements"], v))}
    for kind, r in _waiting(v, appts):
        content = _appt_content(r) if kind == "appointment" else _content(PART[kind][1], r)
        parts.append({"type": kind, "id": r["id"], **content, **({"revised": revised.get(r["id"], False)} if kind == "agreement" else {})})
    return {"parts": parts, "expired": bool(req and req["expired"]), "estimate_after_diagnosis": bool(req and req["estimate_after_diagnosis"]),
            "agreed_total": _agreed(v)}


async def answer(request, body) -> dict:
    sv, t = await resolve(request)
    v = await _load(sv, t)
    req = _request(v, await _appt_rows(sv, t))
    if req is None:
        raise AppError(409, "already_decided", "כבר התקבלה תשובה. רעננו את הדף")
    if req["hash"] != body.hash:
        raise AppError(409, "view_changed", "התוכן השתנה מאז שהוצג. רעננו את הדף")
    if req["expired"]:
        raise AppError(409, "time_passed", "המועד כבר עבר. בעל המקצוע ישלח מועד חדש")
    # one database transaction: every part or none; a lost race is P0001, mapped to 409
    await sv.rpc("answer_request", {"p_owner": t["owner_id"], "p_work_order": t["work_order_id"], "p_token": t["id"],
                                    "p_decision": body.decision.value, "p_snapshot": shown(v), "p_parts": req["parts"]})
    push.queue(request, t["owner_id"], t["work_order_id"], body.decision.value)
    if not await audit.record(request.app.state.sb, t["owner_id"], t["work_order_id"], "customer", "decision",
                              {"decision": body.decision.value, "parts": req["parts"]}):
        log.error("decision recorded without audit entry")  # the decision stands; needs follow-up
    return {"decision": body.decision.value, "recorded": True}


def _alone(req: dict | None) -> None:
    """The one-part routes (pages opened before this version) still answer a request of one part, never a piece of a bigger one."""
    if req and len(req["parts"]) > 1:
        raise AppError(409, "whole_request", "יש יותר מדבר אחד שמחכה לאישור. רעננו את הדף")


async def portal_view(request) -> dict:
    sv, t = await resolve(request)
    v = await _load(sv, t)
    appts = await _appt_rows(sv, t)
    prof = (await sv.select("profiles", {"id": eq(UUID(t["owner_id"]))}) or [{}])[0]
    sh = shown(v)
    sh["customer"] = {k: sh["customer"][k] for k in ("full_name", "address")}  # the phone is in the hash (shown()), never sent: a link holder does not need it
    sh["work_order"] = {**{k: sh["work_order"][k] for k in ("title", "address")}, "in_progress": v["wo"]["status"] == WorkOrderStatus.in_progress}  # the free description is what the professional said at the opening (prices, notes for himself): never sent to the customer; the hash still covers it
    return {**sh, "has_email": bool(v["customer"].get("email")),  # whether, never which (outside "customer": that is what was hashed)
            "expires_at": t["expires_at"],  # the page says how long the link lasts
            "professional": {k: prof.get(k) for k in ("business_name", "full_name", "phone", "website", "a11y_contact_name", "a11y_contact_phone", "a11y_contact_email")},
            "request": _request(v, appts),
            "appointments": _appointments(appts, v["wo"], v["customer"]), "overrun": _overrun(v), "updates": _updates(v),
            "bill": build_bill(v["agreements"], v["changes"], appts, v["events"]),
            "agreements": _revised(_items(Kind.agreement, v["agreements"], v)),
            "permissions": _items(Kind.permission, v["permissions"], v),
            "changes": _items(Kind.change_request, v["changes"], v),
            "events": _events(v), "attachments": _files(v), **_feedback_state(v)}


async def decide(request, body) -> dict:
    sv, t = await resolve(request)
    v = await _load(sv, t)
    rows = {Kind.agreement: v["agreements"], Kind.permission: v["permissions"], Kind.change_request: v["changes"]}[body.type]
    r = next((x for x in rows if x["id"] == str(body.id) and x["status"] in SHOWN[body.type]), None)
    if r is None:
        raise NOT_FOUND
    if r["status"] != Status.pending:
        raise AppError(409, "already_decided", "כבר התקבלה החלטה בבקשה זו")
    if r["version"] != body.version:
        raise AppError(409, "stale_version", "הבקשה עודכנה. רעננו את הדף")
    if view_hash(body.type, r, v) != body.view_hash:
        raise AppError(409, "view_changed", "התוכן השתנה מאז שהוצג. רעננו את הדף")
    _alone(_request(v, await _appt_rows(sv, t)))
    # the database trigger is the authority: a lost race or stale version is P0001, mapped to 409
    await sv.insert("approvals", {
        "owner_id": t["owner_id"], "work_order_id": t["work_order_id"], FK[body.type]: str(body.id),
        "approval_type": body.type.value, "decision": body.decision.value,
        "customer_identity_reference": t["id"], "request_version": body.version,
        "snapshot": shown(v)})  # the database compares it with the locked rows (M1)
    push.queue(request, t["owner_id"], t["work_order_id"], "approved" if body.decision.value == "approved" else "rejected")
    if not await audit.record(request.app.state.sb, t["owner_id"], t["work_order_id"], "customer", "decision",
                              {"type": body.type.value, "id": str(body.id), "decision": body.decision.value, "version": body.version}):
        log.error("decision recorded without audit entry")  # the decision stands; needs follow-up
    return {"type": body.type.value, "id": str(body.id), "decision": body.decision.value, "recorded": True}


# ---- feedback: one optional free-text answer per finished job, stored as a customer-authored event (created_by null) ----
FEEDBACK_REF = "feedback"


def _feedback_state(v: dict) -> dict:
    ev = next((e for e in v["events"] if e["source_reference"] == FEEDBACK_REF), None)
    done = v["wo"]["status"] in (WorkOrderStatus.completed, WorkOrderStatus.closed)
    return {"feedback": None if ev is None else {"text": ev["description"].removeprefix(FEEDBACK_PREFIX), "created_at": ev["created_at"]},
            "can_feedback": done and ev is None}


FEEDBACK_PREFIX = "משוב הלקוח: "


async def feedback(request, text: str) -> dict:
    sv, t = await resolve(request)  # the same per-IP and per-token limits and the same single 404 as every portal call
    v = await _load(sv, t)
    if v["wo"]["status"] not in (WorkOrderStatus.completed, WorkOrderStatus.closed):
        raise AppError(409, "not_completed", "אפשר לכתוב משוב רק אחרי שהעבודה הסתיימה")
    if not _feedback_state(v)["can_feedback"]:
        raise AppError(409, "already_sent", "כבר שלחתם משוב על העבודה הזו")
    # the unique index work_events_one_feedback is the authority against two at once (23505, mapped to 409)
    await sv.insert("work_events", {"owner_id": t["owner_id"], "work_order_id": t["work_order_id"], "event_type": EventType.customer_communication.value,
                                    "description": FEEDBACK_PREFIX + text, "source_type": SourceType.original.value, "source_reference": FEEDBACK_REF})
    push.queue(request, t["owner_id"], t["work_order_id"], "feedback")
    await audit.record(request.app.state.sb, t["owner_id"], t["work_order_id"], "customer", "feedback_sent", {"length": len(text)})
    return {"recorded": True}


async def attachment_url(request, attachment_id: UUID) -> dict:
    sv, t = await resolve(request)
    s = _scope(t)
    rows = await sv.select("attachments", {"id": eq(attachment_id), **s})
    if not rows or rows[0]["event_id"] is None:
        raise NOT_FOUND
    ev = await sv.select("work_events", {"id": eq(UUID(rows[0]["event_id"])), **s, "visibility": eq(Visibility.customer)})
    if not ev:
        raise NOT_FOUND
    return {"url": await sv.sign(rows[0]["storage_path"], SIGN_SECONDS), "expires_in": SIGN_SECONDS}


async def _own_update(request, update_id: UUID) -> tuple[Supabase, dict, dict]:
    sv, t = await resolve(request)
    rows = await sv.select("customer_updates", {"id": eq(update_id), **_scope(t)})  # this work order and owner only
    if not rows:
        raise NOT_FOUND
    return sv, t, rows[0]


async def update_seen(request, update_id: UUID) -> dict:
    """Written once, idempotent. It records that the customer saw the update; it is never an approval."""
    sv, t, u = await _own_update(request, update_id)
    if u["seen_at"] is None:  # conditional: a concurrent first call wins, the other changes nothing
        now = datetime.now(timezone.utc).isoformat()  # the database sets the real time
        if await sv.update("customer_updates", {"id": eq(update_id), **_scope(t), "seen_at": IS_NULL}, {"seen_at": now}):
            await audit.record(request.app.state.sb, t["owner_id"], t["work_order_id"], "customer", "update_seen", {"id": str(update_id)})
    return {"id": str(update_id), "seen": True}


async def update_question(request, update_id: UUID) -> None:
    """Customers no longer send questions (an old open page gets a clear answer); old questions stay on both sides."""
    await _own_update(request, update_id)
    raise NO_QUESTIONS


async def add_email(request, email: str) -> dict:
    """The optional address, asked after a visit was approved. Only fills an empty field: a link holder can never replace an address.
    shortcut: the calendar invite queued at the approval is skipped if the sender ran before the address arrived; later reminders do reach it."""
    sv, t = await resolve(request)
    wo, customer, _ = await _appt_context(sv, t)
    approved = await sv.select("appointments", {**_scope(t), "status": eq(AS.confirmed), "limit": "1"})
    if not request.app.state.settings.customer_email or not approved:
        raise NOT_FOUND
    added = bool(await sv.update("customers", {"id": eq(UUID(customer["id"])), "owner_id": eq(UUID(t["owner_id"])), "email": IS_NULL}, {"email": email}))
    if added:
        await audit.record(request.app.state.sb, t["owner_id"], t["work_order_id"], "customer", "email_added", {})
    return {"saved": added}


async def _own_appointment(sv: Supabase, t: dict, id: UUID) -> dict:
    rows = await sv.select("appointments", {"id": eq(id), **_scope(t)})  # this work order and owner only
    if not rows:
        raise NOT_FOUND
    return rows[0]


async def appointment_response(request, id: UUID, body) -> dict:
    sv, t = await resolve(request)
    r = await _own_appointment(sv, t, id)
    wo, customer, _ = await _appt_context(sv, t)
    if r["version"] != body.version:  # every state change bumps the version, so a page showing an old state can never act
        raise AppError(409, "stale_version", "הפגישה עודכנה. רעננו את הדף")
    if body.response.value == "other_time":
        raise NO_OTHER_TIME
    if body.response.value not in _actions(r, wo):
        raise AppError(409, "invalid_state", "אי אפשר להגיב לפגישה במצבה הנוכחי")
    if appt_hash(r, wo, customer) != body.view_hash:
        raise AppError(409, "view_changed", "התוכן השתנה מאז שהוצג. רעננו את הדף")
    _alone(_request(await _load(sv, t), await _appt_rows(sv, t)))
    # saved before the approval, so the queued e-mail finds it. Only fills an empty field: a link holder can never replace an address.
    email_added = request.app.state.settings.customer_email and bool(body.email) and bool(await sv.update("customers", {"id": eq(UUID(customer["id"])), "owner_id": eq(UUID(t["owner_id"])), "email": IS_NULL},
                                                            {"email": body.email}))
    # all three response fields are always sent, so a new response never inherits an old note or requested time
    patch = {"status": RESULT[body.response.value].value, "responded_by": t["id"], "response_note": body.note, "requested_starts_at": None}
    # the database trigger is the authority; the filters make a concurrent change match nothing
    rows = await sv.update("appointments", {"id": eq(id), **_scope(t), "version": eq(r["version"]), "status": eq(AS(r["status"]))}, patch)
    if not rows:
        raise AppError(409, "status_changed", "הפגישה השתנתה. רעננו את הדף")
    push.queue(request, t["owner_id"], t["work_order_id"], body.response.value)
    await audit.record(request.app.state.sb, t["owner_id"], t["work_order_id"], "customer", "appointment_response",
                       {"id": str(id), "response": body.response.value, "from_version": r["version"], "version": rows[0]["version"],
                        **({"email_added": True} if email_added else {})})
    return {"id": str(id), "status": rows[0]["status"], "version": rows[0]["version"], "recorded": True}


async def appointment_ics(request, id: UUID) -> str:
    sv, t = await resolve(request)
    r = await _own_appointment(sv, t, id)
    _, _, prof = await _appt_context(sv, t)
    return ics.render(r, f"{ics.KIND_LABEL[r['kind']]} - {prof.get('business_name') or prof['full_name']}", r["location"])


# ---- the customer's side of the app: a saved job. A device knows only the jobs it holds a token for; nothing is ever looked up by a name or a number ----
async def app_create(request) -> dict:
    """A live LINK token makes an app token for the same job; an app token never makes another."""
    sv, t = await resolve(request, ("link",))
    wo = await sv.select("work_orders", _wo(t))
    if not wo:
        raise NOT_FOUND
    owner, job = UUID(t["owner_id"]), UUID(t["work_order_id"])
    token = secrets.token_urlsafe(32)
    # a finished job: the saved copy ends when the link it came from ends
    expires = (datetime.now(timezone.utc) + timedelta(days=APP_DAYS)).isoformat() if wo[0]["status"] in OPEN_WO else t["expires_at"]
    row = await sv.insert("portal_tokens", {"owner_id": t["owner_id"], "work_order_id": t["work_order_id"], "kind": "app",
                                            "token_hash": hash_token(token), "expires_at": expires})
    # again, after the insert: a revoke or a finish that ran in between did not see this row
    link = await sv.select("portal_tokens", {"id": eq(UUID(t["id"]))})
    if not link or link[0]["revoked_at"] is not None:
        await sv.update("portal_tokens", {"id": eq(UUID(row["id"]))}, {"revoked_at": datetime.now(timezone.utc).isoformat()})
        raise NOT_FOUND
    wo = await sv.select("work_orders", _wo(t))
    if not wo or wo[0]["status"] not in OPEN_WO:
        expires = link[0]["expires_at"]
        await sv.update("portal_tokens", {"id": eq(UUID(row["id"]))}, {"expires_at": expires})
    await _cap(sv, owner, job, "app", MAX_APP_TOKENS)
    await audit.record(request.app.state.sb, owner, job, "customer", "app_saved", {})
    return {"token": token, "id": row["id"], "job": t["work_order_id"], "expires_at": expires}


async def app_card(request) -> dict:
    """The one line of the customer's job list."""
    sv, t = await resolve(request, ("app",))
    v = await _load(sv, t)
    appts = await _appt_rows(sv, t)
    prof = (await sv.select("profiles", {"id": eq(UUID(t["owner_id"]))}) or [{}])[0]
    req = _request(v, appts)
    now = datetime.now(timezone.utc)
    visit = min((ics.ts(a["starts_at"]) for a in appts if a["status"] == AS.confirmed and ics.ts(a["starts_at"]) > now), default=None)
    status = v["wo"]["status"]
    state = ("finished" if status in (WorkOrderStatus.completed, WorkOrderStatus.closed) else "waiting" if req and not req["expired"]
             else "work" if status == WorkOrderStatus.in_progress else "visit" if visit else "open")
    return {"job": t["work_order_id"], "business": prof.get("business_name") or prof.get("full_name") or "", "title": v["wo"]["title"],
            "state": state, "visit_at": visit.isoformat() if visit and state == "visit" else None,
            "asks": list(dict.fromkeys(p["type"] for p in req["parts"])) if state == "waiting" else []}  # kinds only: the sums are on the job's page


async def app_remove(request) -> dict:
    """"Remove from this phone": the device's own token ends."""
    sv, t = await resolve(request, ("app",))
    await sv.update("portal_tokens", {"id": eq(UUID(t["id"]))}, {"revoked_at": datetime.now(timezone.utc).isoformat()})
    await audit.record(request.app.state.sb, t["owner_id"], t["work_order_id"], "customer", "app_removed", {})
    return {"removed": True}


PUSH_KINDS = ("app", "member")  # a member's subscription hears of a job that is new to the phone


async def push_config(request) -> dict:
    await resolve(request, PUSH_KINDS)
    p = request.app.state.push
    return {"enabled": p.enabled, "public_key": p.public_key if p.enabled else None}


async def push_on(request, body) -> dict:
    sv, t = await resolve(request, PUSH_KINDS)
    if not request.app.state.push.enabled:
        raise AppError(503, "push_unavailable", "התראות לטלפון עדיין לא זמינות")
    row = {"endpoint": body.endpoint, "p256dh": body.p256dh, "auth": body.auth}
    if not await sv.update("customer_push_subscriptions", {"token_id": eq(UUID(t["id"]))}, {**row, "disabled_at": None}):
        await sv.insert("customer_push_subscriptions", {"token_id": t["id"], **row})
    return {"subscribed": True}


async def push_off(request) -> dict:
    sv, t = await resolve(request, PUSH_KINDS)
    await sv.update("customer_push_subscriptions", {"token_id": eq(UUID(t["id"]))}, {"disabled_at": datetime.now(timezone.utc).isoformat()})
    return {"subscribed": False}


# ---- the full sync (docs/CUSTOMER_SYNC.md) ----
# An invite and a member belong to a customer card. What they reach: the jobs that were SENT, of that card and of the same professional's other cards
# with the same phone number. Never another professional's.

def wa_phone_ok(phone: str | None) -> bool:
    """The same rule as waUrl in the frontend: a number a WhatsApp message can be opened to."""
    d = re.sub(r"[^0-9+]", "", phone or "")
    d = d[1:] if d.startswith("+") else d[2:] if d.startswith("00") else "972" + d[1:] if d.startswith("0") else d
    return re.fullmatch(r"[0-9]{9,15}", d) is not None


async def phone_group(sv: Supabase, owner_id: UUID, customer_id: UUID) -> tuple[dict, set[UUID]]:
    """(the card, the ids of this owner's cards with the same phone). A number that cannot be normalised matches only its own card,
    and so do a filler number (050-0000000) and the professional's own: they stand for "no number", not for one person.
    shortcut: reads the owner's customers each time; a stored normalised column when a professional has thousands."""
    rows = await sv.select_all("customers", {"owner_id": eq(owner_id), "order": "created_at.asc,id.asc"})
    me = next((c for c in rows if c["id"] == str(customer_id)), None)
    if me is None:
        raise NOT_FOUND
    n = normalize_phone(me["phone"])
    if n and len(set(n[-7:])) == 1:
        n = None
    if n and n == normalize_phone((await sv.select("profiles", {"id": eq(owner_id)}) or [{}])[0].get("phone")):
        n = None
    return me, {customer_id, *(UUID(c["id"]) for c in rows if n and normalize_phone(c["phone"]) == n)}


async def _sent_jobs(sv: Supabase, owner_id: UUID, customers: set[UUID]) -> dict[str, str]:
    """job id -> until when a phone may keep it now. Sent: it has a link that was not revoked (the cap always leaves the newest ones, while a stop,
    a phone change and anonymising revoke them all). Finished: no longer than its links, as AFTER_DONE_DAYS set them."""
    jobs = await sv.select_all("work_orders", {"owner_id": eq(owner_id), "customer_id": any_ids(customers), "order": "created_at.desc,id.desc"})
    jobs = [w for w in jobs if w["status"] != WorkOrderStatus.draft]
    if not jobs:
        return {}
    links = await sv.select_all("portal_tokens", {"owner_id": eq(owner_id), "work_order_id": any_ids({UUID(w["id"]) for w in jobs}),
                                                  "kind": "eq.link", "revoked_at": IS_NULL, "order": "created_at.asc,id.asc"})
    last: dict[str, datetime] = {}
    for t in links:
        end = datetime.fromisoformat(t["expires_at"])
        last[t["work_order_id"]] = max(end, last.get(t["work_order_id"], end))
    now = datetime.now(timezone.utc)
    return {w["id"]: (now + timedelta(days=APP_DAYS) if w["status"] in OPEN_WO else last[w["id"]]).isoformat()
            for w in jobs if w["id"] in last and (w["status"] in OPEN_WO or last[w["id"]] > now)}


async def _business(sv: Supabase, owner_id: str) -> str:
    p = (await sv.select("profiles", {"id": eq(UUID(owner_id))}) or [{}])[0]
    return p.get("business_name") or p.get("full_name") or "בעל המקצוע"


async def _cap_customer(sv: Supabase, owner_id: UUID, customer_id: UUID, kind: str, keep: int) -> None:
    live = await sv.select("portal_tokens", {"owner_id": eq(owner_id), "customer_id": eq(customer_id), "kind": f"eq.{kind}", "revoked_at": IS_NULL,
                                             "order": "created_at.desc,id.desc"})
    for old in live[keep:]:
        await _end(sv, old["id"])


async def _end(sv: Supabase, token_id: str) -> None:
    await sv.update("portal_tokens", {"id": eq(UUID(token_id))}, {"revoked_at": datetime.now(timezone.utc).isoformat()})


async def create_invite(factory, settings, owner_id: UUID, customer_id: UUID) -> str:
    """The route has verified that the card is the user's. Returns the address of the join page; only the hash is kept."""
    if not settings.portal_base_url:
        raise UNAVAILABLE
    sv = factory.service()
    token = secrets.token_urlsafe(32)
    await sv.insert("portal_tokens", {"owner_id": str(owner_id), "customer_id": str(customer_id), "kind": "invite", "token_hash": hash_token(token),
                                      "expires_at": (datetime.now(timezone.utc) + timedelta(days=settings.portal_token_days)).isoformat()})
    await _cap_customer(sv, owner_id, customer_id, "invite", MAX_INVITES)
    await audit.record(factory, owner_id, None, "professional", "app_invite_created", {"customer_id": str(customer_id)})
    return f"{settings.portal_base_url}/join.html#{token}"


async def first_invite(factory, settings, owner_id: UUID, wo_id: UUID) -> str | None:
    """The invite of the customer's FIRST message, or None. Never fails the sending."""
    try:
        sv = factory.service()
        wo = await sv.select("work_orders", {"id": eq(wo_id), "owner_id": eq(owner_id)})
        if not wo:
            return None
        cid = UUID(wo[0]["customer_id"])
        me, group = await phone_group(sv, owner_id, cid)
        if not wa_phone_ok(me["phone"]):
            return None
        made = await sv.select("portal_tokens", {"owner_id": eq(owner_id), "customer_id": any_ids(group), "order": "created_at.desc,id.desc", "limit": "50"})
        if made:  # again only while nothing of it was opened and it is minutes old: the professional pressed send twice
            newest = made[0]
            if newest["kind"] != "invite" or newest["revoked_at"] or newest.get("last_used_at") or datetime.now(timezone.utc) - datetime.fromisoformat(newest["created_at"]) >= INVITE_AGAIN:
                return None
        return await create_invite(factory, settings, owner_id, cid)
    except AppError:
        log.warning("invite not added to the message")
        return None


async def app_status(factory, owner_id: UUID, customer_id: UUID) -> dict:
    sv = factory.service()
    me, group = await phone_group(sv, owner_id, customer_id)
    live = await sv.select("portal_tokens", {"owner_id": eq(owner_id), "customer_id": any_ids(group), "kind": "eq.member", "revoked_at": IS_NULL,
                                             "order": "created_at.asc,id.asc"})
    now = datetime.now(timezone.utc)
    phones = [t["created_at"] for t in live if datetime.fromisoformat(t["expires_at"]) > now]  # oldest first
    invites = await sv.select("portal_tokens", {"owner_id": eq(owner_id), "customer_id": any_ids(group), "kind": "eq.invite", "revoked_at": IS_NULL})
    return {"connected_since": phones[0] if phones else None, "last_joined": phones[-1] if phones else None, "phones": len(phones),
            "invite_open": any(datetime.fromisoformat(t["expires_at"]) > now for t in invites), "can_invite": wa_phone_ok(me["phone"])}


async def app_disconnect(factory, owner_id: UUID, customer_id: UUID) -> dict:
    """"ניתוק מהאפליקציה": invites, members and the saved jobs of this customer end. The links in the messages keep working."""
    sv = factory.service()
    _, group = await phone_group(sv, owner_id, customer_id)
    now = {"revoked_at": datetime.now(timezone.utc).isoformat()}
    await sv.update("portal_tokens", {"owner_id": eq(owner_id), "customer_id": any_ids(group), "revoked_at": IS_NULL}, now)  # members take their tokens with them
    jobs = await sv.select_all("work_orders", {"owner_id": eq(owner_id), "customer_id": any_ids(group), "order": "created_at.asc,id.asc"})
    if jobs:
        await sv.update("portal_tokens", {"owner_id": eq(owner_id), "work_order_id": any_ids({UUID(w["id"]) for w in jobs}), "kind": "eq.app",
                                          "revoked_at": IS_NULL}, now)
    await audit.record(factory, owner_id, None, "professional", "app_disconnected", {"customer_id": str(customer_id)})
    return {"disconnected": True}


async def join_preview(request) -> dict:
    sv, t = await resolve(request, ("invite",))
    return {"business": await _business(sv, t["owner_id"])}


async def join(request) -> dict:
    """A press on the join page. An invite works until it expires: an iPhone needs it in Safari and again in the installed app."""
    sv, t = await resolve(request, ("invite",))
    business = await _business(sv, t["owner_id"])
    owner, cid = UUID(t["owner_id"]), UUID(t["customer_id"])
    token = secrets.token_urlsafe(32)
    row = await sv.insert("portal_tokens", {"owner_id": t["owner_id"], "customer_id": t["customer_id"], "kind": "member", "token_hash": hash_token(token),
                                            "expires_at": (datetime.now(timezone.utc) + timedelta(days=MEMBER_DAYS)).isoformat()})
    again = await sv.select("portal_tokens", {"id": eq(UUID(t["id"]))})  # a disconnect or a new phone number in between did not see this row
    if not again or again[0]["revoked_at"] is not None:
        await _end(sv, row["id"])
        raise NOT_FOUND
    now = datetime.now(timezone.utc)
    seats = await sv.select("portal_tokens", {"owner_id": eq(owner), "customer_id": eq(cid), "kind": "eq.member", "revoked_at": IS_NULL,
                                              "order": "created_at.asc,id.asc"})
    seats = [s["id"] for s in seats if datetime.fromisoformat(s["expires_at"]) > now]
    if row["id"] not in seats[:MAX_MEMBERS]:  # full: the new phone is refused, a joined one is never pushed out
        await _end(sv, row["id"])
        raise NOT_FOUND
    if datetime.fromisoformat(t["expires_at"]) > now + INVITE_AFTER_JOIN:
        await sv.update("portal_tokens", {"id": eq(UUID(t["id"]))}, {"expires_at": (now + INVITE_AFTER_JOIN).isoformat()})
    await audit.record(request.app.state.sb, owner, None, "customer", "app_joined", {"customer_id": t["customer_id"]})
    return {"token": token, "id": row["id"], "customer": t["customer_id"], "business": business}


async def leave(request) -> dict:
    sv, t = await resolve(request, ("member",))
    await _end(sv, t["id"])  # the database ends the app tokens it got
    await audit.record(request.app.state.sb, t["owner_id"], None, "customer", "app_left", {"customer_id": t["customer_id"]})
    return {"left": True}


async def sync(request, held: list[UUID]) -> dict:
    """The phone says which jobs it already has; it gets an app token for each sent job it lacks, and hears which of its own are not available."""
    sv, t = await resolve(request, ("member",))
    owner, cid = UUID(t["owner_id"]), UUID(t["customer_id"])
    _, group = await phone_group(sv, owner, cid)
    ok = await _sent_jobs(sv, owner, group)
    have = list(dict.fromkeys(str(x) for x in held))
    made = []
    todo = [(j, u) for j, u in ok.items() if j not in have][:SYNC_MAX]
    if todo:  # each such call writes a row per job: a phone that asks again and again is slowed
        request.app.state.sync_limiter.hit("member:" + t["id"])
    for job, until in todo:
        await sv.update("portal_tokens", {"owner_id": eq(owner), "member_id": eq(UUID(t["id"])), "work_order_id": eq(UUID(job)), "revoked_at": IS_NULL},
                        {"revoked_at": datetime.now(timezone.utc).isoformat()})  # one live token per member and job
        token = secrets.token_urlsafe(32)
        row = await sv.insert("portal_tokens", {"owner_id": t["owner_id"], "work_order_id": job, "kind": "app", "member_id": t["id"],
                                                "token_hash": hash_token(token), "expires_at": until})
        made.append({"token": token, "id": row["id"], "job": job, "expires_at": until})
    if made:
        # again after the inserts: a stop, a finish, a disconnect or a new phone number in between did not see these rows
        me = await sv.select("portal_tokens", {"id": eq(UUID(t["id"]))})
        still = {}
        if me and me[0]["revoked_at"] is None:
            still = await _sent_jobs(sv, owner, (await phone_group(sv, owner, cid))[1])
        for m in list(made):
            if m["job"] not in still:
                await _end(sv, m["id"])
                made.remove(m)
            elif datetime.fromisoformat(still[m["job"]]) < datetime.fromisoformat(m["expires_at"]):
                await sv.update("portal_tokens", {"id": eq(UUID(m["id"]))}, {"expires_at": still[m["job"]]})
                m["expires_at"] = still[m["job"]]
        if made:
            await audit.record(request.app.state.sb, owner, None, "customer", "app_synced", {"customer_id": t["customer_id"], "count": len(made)})
    return {"business": await _business(sv, t["owner_id"]), "jobs": made, "mine": [j for j in have if j in ok], "gone": [j for j in have if j not in ok]}
