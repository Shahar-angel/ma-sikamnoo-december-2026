"""In-memory Supabase: JWKS, PostgREST (eq / is.null filters, RLS by JWT sub, column grants, service role),
the relevant constraints and triggers of the migrations, the pre-approval RPC and private storage."""
import json
import re
import uuid
from datetime import date, datetime, time, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal

import httpx
import jwt

MAX_ROWS = 1000
PUB = "pub-key-for-tests"
SECRET = "sb_secret_DO_NOT_LOG_123"
URL = "https://proj.supabase.test"
UID = r"[0-9a-f-]{36}"
MIMES = {"image/jpeg", "image/png", "image/webp", "audio/mpeg", "audio/mp4", "audio/webm", "audio/wav", "audio/ogg", "application/pdf"}

ALL = {"profiles", "customers", "work_orders", "work_agreements", "permissions", "change_requests", "work_events",
       "approvals", "attachments", "audit_log", "portal_tokens", "ai_tasks", "notifications", "customer_updates", "app_settings", "appointments", "appointment_events", "reminders", "appointment_reminder_prefs",
       "calendar_connections", "calendar_oauth_states", "calendar_jobs", "terms_acceptances", "news_seen", "push_subscriptions", "customer_push_subscriptions"}
CAL_FNS = {"create_calendar_state", "consume_calendar_state", "save_calendar_connection", "get_calendar_connection", "set_calendar_state",
           "disconnect_calendar", "claim_calendar_jobs", "finish_calendar_job"}
GRANTS = {t: {"select", "insert", "update"} for t in ALL - {"work_events", "approvals", "audit_log", "portal_tokens", "customer_updates", "app_settings", "appointment_events", "reminders", "calendar_connections", "calendar_oauth_states", "calendar_jobs", "terms_acceptances", "news_seen", "push_subscriptions", "customer_push_subscriptions"}}
GRANTS |= {"work_events": {"select", "insert"}, "approvals": {"select"}, "audit_log": {"select"},
           "customer_updates": {"select"}, "app_settings": {"select"}, "appointment_events": {"select"}, "reminders": {"select"},
           "calendar_connections": {"select"}, "calendar_jobs": {"select"}, "calendar_oauth_states": set(), "terms_acceptances": {"select"},
           "news_seen": {"select", "insert"}, "push_subscriptions": {"select", "insert", "update"},
           "customer_push_subscriptions": set()}  # round 4: only definer functions write  # portal_tokens: none; customer_updates/app_settings: the backend (service) writes
INSERT_COLS = {
    "profiles": {"id", "full_name", "notifications", "phone", "business_name", "vat_mode", "diagnosis_enabled", "a11y_contact_name", "a11y_contact_phone", "a11y_contact_email", "website", "owner_email"},
    "customers": {"owner_id", "full_name", "phone", "email", "address"},
    "work_orders": {"owner_id", "customer_id", "title", "description", "address", "status"},
    "work_agreements": {"owner_id", "work_order_id", "total_amount", "currency", "terms", "status", "items", "net_amount", "add_vat",
                         "is_estimate", "overrun_cap"},
    "permissions": {"owner_id", "work_order_id", "permission_type", "maximum_amount", "permitted_scope", "conditions", "valid_until", "status"},
    "change_requests": {"owner_id", "work_order_id", "description", "additional_amount", "additional_time", "status", "items", "net_amount",
                        "add_vat"},
    "work_events": {"owner_id", "work_order_id", "event_type", "description", "source_type", "source_reference", "visibility",
                    "created_by", "corrects_event_id"},
    "attachments": {"owner_id", "work_order_id", "event_id", "file_name", "file_type", "storage_path"},
    "appointments": {"owner_id", "work_order_id", "kind", "starts_at", "duration_minutes", "note", "net_amount", "add_vat"},
    "appointment_reminder_prefs": {"appointment_id", "owner_id", "work_order_id", "day_before", "hours_before"},
    "ai_tasks": {"owner_id", "work_order_id", "task_type", "input_reference", "result", "confidence", "status", "expires_at"},
    "notifications": {"owner_id", "work_order_id", "notification_type", "destination", "status", "sent_at"},
    "news_seen": {"owner_id", "event_id"},
    "push_subscriptions": {"owner_id", "endpoint", "endpoint_hash", "p256dh", "auth"},
}
UPDATE_COLS = {
    "profiles": {"full_name", "notifications", "phone", "business_name", "vat_mode", "diagnosis_enabled", "a11y_contact_name", "a11y_contact_phone", "a11y_contact_email", "website", "owner_email", "news_seen_at"},
    "customers": {"full_name", "phone", "email", "address"},
    "work_orders": {"title", "description", "address", "status"},
    "work_agreements": {"total_amount", "currency", "terms", "status", "items", "net_amount", "add_vat", "is_estimate", "overrun_cap"},
    "permissions": {"maximum_amount", "permitted_scope", "conditions", "valid_until", "status"},
    "change_requests": {"description", "additional_amount", "additional_time", "status", "items", "net_amount", "add_vat"},
    "attachments": {"transcription_text"},
    "appointments": {"starts_at", "status"},
    "appointment_reminder_prefs": {"day_before", "hours_before"},
    "ai_tasks": {"work_order_id", "result", "confidence", "status", "rev", "expires_at"},
    "notifications": {"status", "sent_at"},
    "push_subscriptions": {"disabled_at"},
}
NOT_NULL = {"profiles": {"full_name"}, "customers": {"full_name", "phone", "address"}, "work_orders": {"customer_id", "title"},
            "work_agreements": {"terms"}, "permissions": {"maximum_amount", "permitted_scope"},
            "change_requests": {"description"}, "work_events": {"event_type", "description", "source_type"},
            "attachments": {"file_name", "file_type", "storage_path"},
            "ai_tasks": {"task_type"}, "notifications": {"notification_type", "destination", "work_order_id"}}
AMOUNTS = {"total_amount", "maximum_amount", "additional_amount", "net_amount", "overrun_cap"}
CENT = Decimal("0.01")
KINDS = ("part", "labor", "other")
EVENT_TYPES = {"initial_diagnosis", "original_agreement", "price_documentation", "customer_communication", "new_finding", "change",
               "approval", "file", "work_progress", "completion_summary", "correction", "system", "appointment"}
SOURCES = {"original", "ai_extracted", "ai_inference", "professional_confirmed", "customer_approved"}
TARGET = {"agreement": ("work_agreements", "agreement_id"), "change_request": ("change_requests", "change_request_id"),
          "permission": ("permissions", "permission_id")}


OPEN_WO = ("open", "awaiting_customer_approval", "awaiting_action", "in_progress")


def _dt(v):
    d = v if isinstance(v, datetime) else datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    if d.tzinfo is None:
        raise Err(400, "22007")
    return d.astimezone(timezone.utc)


def _iso(d):
    return d.astimezone(timezone.utc).isoformat()


def _il(v):
    """Asia/Jerusalem as the migration prints it: UTC+2, UTC+3 from the Friday before the last Sunday of March (02:00)
    to the last Sunday of October (02:00 summer time). Windows has no tz database for zoneinfo."""
    d = _dt(v)
    sun = lambda m: date(d.year, m, 31) - timedelta(days=(date(d.year, m, 31).weekday() + 1) % 7)
    start = datetime.combine(sun(3) - timedelta(days=2), time(0, 0), timezone.utc)
    end = datetime.combine(sun(10), time(0, 0), timezone.utc) - timedelta(hours=1)
    return (d + timedelta(hours=3 if start <= d < end else 2)).strftime("%d.%m.%Y %H:%M")


def _off(v):
    """Israel's UTC offset in hours at that instant (same rule as _il)."""
    d = _dt(v)
    sun = lambda m: date(d.year, m, 31) - timedelta(days=(date(d.year, m, 31).weekday() + 1) % 7)
    return 3 if datetime.combine(sun(3) - timedelta(days=2), time(0, 0), timezone.utc) <= d < datetime.combine(sun(10), time(0, 0), timezone.utc) - timedelta(hours=1) else 2


def _from_local(naive_local):
    """A local wall-clock time (naive) as a UTC instant. Good enough away from the two switch hours."""
    guess = naive_local.replace(tzinfo=timezone.utc) - timedelta(hours=3)
    return naive_local.replace(tzinfo=timezone.utc) - timedelta(hours=_off(guess))


def _shift(d):
    """Quiet hours 21:00-07:00 Israel: a time inside moves to 20:00 of the evening before it."""
    loc = d + timedelta(hours=_off(d))
    if loc.hour >= 21:
        return _from_local(loc.replace(hour=20, minute=0, second=0, microsecond=0, tzinfo=None))
    if loc.hour < 7:
        return _from_local(loc.replace(hour=20, minute=0, second=0, microsecond=0, tzinfo=None) - timedelta(days=1))
    return d


def _next_morning():
    t = datetime.now(timezone.utc)
    return _from_local((t + timedelta(hours=_off(t)) + timedelta(days=1)).replace(hour=7, minute=0, second=0, microsecond=0, tzinfo=None))


_last = datetime.min.replace(tzinfo=timezone.utc)


def now():
    """Strictly increasing: the OS clock can repeat or step back (time sync, resume from sleep), and "latest by created_at" must not flip."""
    global _last
    _last = max(datetime.now(timezone.utc), _last + timedelta(microseconds=1))
    return _last.isoformat()


class Err(Exception):
    def __init__(self, status, code):
        self.status, self.code = status, code


class FakeSupabase:
    def __init__(self, public_key, kid):
        self.public_key, self.kid = public_key, kid
        self.tables = {t: [] for t in ALL}
        self.usage = {}  # usage_hit counters: scope -> hits today
        self.voice = {}  # voice_seconds: owner -> seconds this month
        self.key_fingerprint = None  # message_key
        self.optouts = set()  # message_optouts: (channel, dest_hash)
        self.unsubscribe_tokens = {}  # token_hash -> (channel, dest_hash)
        self.auth_emails = {}  # owner id -> auth.users e-mail (read by claim_reminders)
        self.auth_unconfirmed = set()  # owner ids whose e-mail is not confirmed (email_confirmed_at is null)
        self.objects = {}  # storage path -> (bytes, content type)
        self.signed = []  # (path, expiresIn, role)
        self.log = []  # (method, table, params, body, headers)
        self.jwks_calls = 0
        self.jwks_keys = None  # set by the test
        self.fail = None  # "timeout" | "down" | status int | "garbage" | (status, code) | "jwks"
        self.fail_table = None  # limit `fail` to one table (e.g. "attachments", "audit_log")
        self.fail_storage = None
        self.before_patch = None  # callback(table, params) to simulate a concurrent writer
        self.tables["app_settings"].append({"id": True, "vat_rate": Decimal("18.00")})
        # Auth (GoTrue) for the browser E2E: the page talks to these endpoints, never the backend
        self.signing_key = None  # private key that matches public_key: set it to let /auth/v1 mint tokens
        self.users = {}  # email -> {"id", "password", "confirmed"}
        self.refresh_tokens = {}  # refresh token -> email
        self.autoconfirm = True  # False: signup returns a user without a session
        self.token_ttl = 3600
        self.auth_log = []  # (method, path[, query]); never a password or a token

    def transport(self):
        return httpx.MockTransport(self.handle)

    def err(self, status, code):
        return httpx.Response(status, json={"code": code, "message": "secret-detail", "details": "internal"})

    def ok(self, status, data):
        return httpx.Response(status, content=json.dumps(data, default=float), headers={"content-type": "application/json"})

    # ---- entry ----
    def handle(self, req: httpx.Request):
        path = req.url.path
        if path == "/auth/v1/.well-known/jwks.json":
            self.jwks_calls += 1
            if self.fail == "jwks":
                return httpx.Response(500)
            return httpx.Response(200, json={"keys": self.jwks_keys})
        if path.startswith("/auth/v1/"):
            return self.gotrue(req, path.removeprefix("/auth/v1/"))
        params = dict(req.url.params.multi_items())
        is_json = req.headers.get("content-type", "").startswith("application/json")
        body = json.loads(req.content, parse_float=Decimal) if req.content and is_json else None
        name = path.removeprefix("/rest/v1/") if path.startswith("/rest/v1/") else path
        self.log.append((req.method, name, params, body, dict(req.headers)))
        try:
            role, sub = self.auth(req)
            if path.startswith("/storage/v1/"):
                if self.fail_storage:
                    return self.err(*self.fail_storage)
                return self.storage(req, path, role, sub, body)
            if self.fail and self.fail != "jwks" and self.fail_table in (None, name):
                return self.failure(req)
            if name.startswith("rpc/"):
                return self.rpc(name[4:], role, body, sub)
            if name not in self.tables:
                return self.err(404, "PGRST205")
            return self.rest(req.method, name, params, body, role, sub)
        except Err as e:
            return self.err(e.status, e.code)

    def mint(self, email):
        u = self.users[email]
        exp = int(datetime.now(timezone.utc).timestamp()) + self.token_ttl
        at = jwt.encode({"sub": u["id"], "aud": "authenticated", "iss": f"{URL}/auth/v1", "role": "authenticated", "email": email, "exp": exp},
                        self.signing_key, algorithm="ES256", headers={"kid": self.kid})
        rt = uuid.uuid4().hex
        self.refresh_tokens[rt] = email
        return {"access_token": at, "token_type": "bearer", "expires_in": self.token_ttl, "expires_at": exp, "refresh_token": rt,
                "user": {"id": u["id"], "email": email}}

    def gotrue(self, req, route):
        """signup, token (password / refresh_token), recover, logout, user: the answers and error codes of Supabase Auth."""
        def bad(status, code, msg="x"):
            return httpx.Response(status, json={"code": status, "error_code": code, "msg": msg})

        self.auth_log.append((req.method, route, req.url.query.decode()))
        if req.headers.get("apikey") != PUB:
            return bad(401, "no_authorization")
        body = json.loads(req.content) if req.content else {}
        email = str(body.get("email", "")).strip().lower()
        if route == "signup":
            if "@" not in email:
                return bad(400, "email_address_invalid")
            if len(body.get("password", "")) < 6:
                return bad(422, "weak_password")
            if email in self.users:
                return bad(422, "user_already_exists")
            self.users[email] = {"id": str(uuid.uuid4()), "password": body["password"], "confirmed": self.autoconfirm}
            return httpx.Response(200, json=self.mint(email) if self.autoconfirm else {"id": self.users[email]["id"], "email": email})
        if route == "token":
            grant = req.url.params.get("grant_type")
            if grant == "password":
                u = self.users.get(email)
                if not u or u["password"] != body.get("password"):
                    return bad(400, "invalid_credentials")
                if not u["confirmed"]:
                    return bad(400, "email_not_confirmed")
                return httpx.Response(200, json=self.mint(email))
            if grant == "refresh_token":
                em = self.refresh_tokens.pop(body.get("refresh_token"), None)
                return httpx.Response(200, json=self.mint(em)) if em else bad(400, "refresh_token_not_found")
            return bad(400, "validation_failed")
        if route == "recover":
            return httpx.Response(200, json={})  # same answer whether the account exists
        if route == "logout":
            return httpx.Response(204) if req.headers.get("authorization", "").startswith("Bearer ") else bad(401, "no_authorization")
        if route == "user":
            try:
                sub = jwt.decode(req.headers.get("authorization", "")[7:], self.public_key, algorithms=["ES256"], audience="authenticated")
            except jwt.PyJWTError:
                return bad(401, "bad_jwt")
            if req.method == "PUT":  # the recovery link's session sets a new password
                u = next((v for v in self.users.values() if v["id"] == sub["sub"]), None)
                pw = body.get("password", "")
                if u is None:
                    return bad(401, "bad_jwt")
                if len(pw) < 6:
                    return bad(422, "weak_password")
                if pw == u["password"]:
                    return bad(422, "same_password")
                u["password"] = pw
            return httpx.Response(200, json={"id": sub["sub"], "email": sub.get("email")})
        return bad(404, "not_found")

    def failure(self, req):
        if self.fail == "timeout":
            raise httpx.ReadTimeout("t", request=req)
        if self.fail == "down":
            raise httpx.ConnectError("c", request=req)
        if isinstance(self.fail, tuple):
            return self.err(*self.fail)
        if isinstance(self.fail, int):
            return self.err(self.fail, "XX000")
        return httpx.Response(200, text="<html>")  # garbage

    def auth(self, req):
        key = req.headers.get("apikey")
        if key == SECRET:
            return "service", None  # a secret key is not a JWT: it only goes in apikey
        if key != PUB:
            raise Err(401, "PGRST301")
        try:
            sub = jwt.decode(req.headers.get("authorization", "")[7:], self.public_key, algorithms=["ES256"], audience="authenticated")["sub"]
        except jwt.PyJWTError:
            raise Err(401, "PGRST301")
        return "user", sub

    # ---- storage ----
    def storage(self, req, path, role, sub, body):
        rest = path.removeprefix("/storage/v1/object/")
        if rest.startswith("sign/work-files/"):
            name = rest.removeprefix("sign/work-files/")
            if role == "user" and name.split("/")[0] != sub:  # select policy
                raise Err(400, "")
            if name not in self.objects:
                raise Err(404, "")
            self.signed.append((name, body["expiresIn"], role))
            return self.ok(200, {"signedURL": f"/object/sign/work-files/{name}?token=SIGNTOKEN"})
        name = rest.removeprefix("work-files/")
        if req.method == "DELETE" and role == "service":  # the purge job
            if self.objects.pop(name, None) is None:
                raise Err(404, "")
            return self.ok(200, {"message": "Successfully deleted"})
        if role != "user" or not re.fullmatch(f"{UID}/{UID}/{UID}(\\.[a-z0-9]{{1,5}})?", name):
            raise Err(403, "")
        owner, wo = name.split("/")[:2]
        if owner != sub or not any(w["id"] == wo and w["owner_id"] == sub for w in self.tables["work_orders"]):
            raise Err(403, "")  # insert policy
        if req.headers.get("x-upsert") != "false" or name in self.objects:
            raise Err(409, "")
        ctype = req.headers.get("content-type")
        if ctype not in MIMES:
            raise Err(415, "")
        if len(req.content) > 26214400:
            raise Err(413, "")
        self.objects[name] = (req.content, ctype)
        return self.ok(200, {"Key": f"work-files/{name}"})

    # ---- rpc ----
    def rpc(self, fn, role, body, sub=None):
        if role == "user" and fn == "search_customers":
            return self.ok(200, self.search_customers(sub, body["p_q"]))
        if role == "user" and fn == "accept_terms":
            if not any(r["owner_id"] == sub and r["version"] == body["p_version"] for r in self.tables["terms_acceptances"]):
                self.tables["terms_acceptances"].append({"owner_id": sub, "version": body["p_version"], "accepted_at": now()})
            return self.ok(200, True)
        if role == "service" and fn == "answer_request":
            return self.ok(200, self.answer_request(body))
        if role == "service" and fn == "usage_hit":
            self.usage[body["p_scope"]] = self.usage.get(body["p_scope"], 0) + 1
            return self.ok(200, self.usage[body["p_scope"]] <= body["p_limit"])
        if role == "service" and fn == "voice_seconds":
            self.voice[body["p_owner"]] = max(self.voice.get(body["p_owner"], 0) + body["p_add"], 0)
            return self.ok(200, self.voice[body["p_owner"]])
        if role == "service" and fn == "claim_reminders":
            return self.ok(200, self.claim_reminders(body["p_limit"]))
        if role == "service" and fn == "reminder_calendar":
            return self.ok(200, self.reminder_calendar(body["p_id"]))
        if role == "service" and fn == "finish_reminder":
            return self.ok(200, self.finish_reminder(body))
        if role == "service" and fn == "message_gate":
            return self.ok(200, [{"code": self.message_gate(body)}])
        if role == "service" and fn == "message_key_check":
            self.key_fingerprint = self.key_fingerprint or body["p_fingerprint"]
            return self.ok(200, self.key_fingerprint == body["p_fingerprint"])
        if role == "service" and fn == "message_housekeeping":
            return self.ok(200, True)
        if role == "service" and fn == "unsubscribe":
            return self.ok(200, [{"result": self.unsubscribe(body["p_token_hash"])}])
        if role == "service" and fn == "response_pushed":
            hit = [r for r in self.tables["reminders"] if (r["owner_id"], r["work_order_id"], r["audience"], r["kind"], r["status"])
                   == (body["p_owner_id"], body["p_work_order_id"], "professional", "response", "pending")]
            for r in hit:
                r.update(status="skipped", error_code="push_delivered", finished_at=now())
            return self.ok(200, bool(hit))
        if role == "service" and fn in CAL_FNS:
            return self.ok(200, getattr(self, "rpc_" + fn)(body))
        if fn != "apply_preapproved_change" or role != "service":
            raise Err(403, "42501")
        c = self.by_id("change_requests", body["p_change_id"])
        p = self.by_id("permissions", body["p_permission_id"])
        if not c or not p or c["work_order_id"] != p["work_order_id"] or c["owner_id"] != p["owner_id"]:
            raise Err(400, "P0001")
        if c["status"] not in ("draft", "pending") or c["version"] != body["p_version"]:
            raise Err(400, "P0001")
        if p["status"] != "approved" or (p["valid_until"] and datetime.fromisoformat(p["valid_until"]) < datetime.now(timezone.utc)):
            return self.ok(200, False)
        ids = {x["id"] for x in self.tables["permissions"] if x.get("agreement_id") and x["work_order_id"] == p["work_order_id"]} \
            if p.get("agreement_id") else {p["id"]}  # cumulative over every agreement-linked permission of the work order
        used = sum((r["additional_amount"] for r in self.tables["change_requests"]
                    if r["covered_by_permission_id"] in ids and r["status"] == "pre_approved"), Decimal(0))
        if used + c["additional_amount"] > p["maximum_amount"]:
            return self.ok(200, False)
        c.update(status="pre_approved", covered_by_permission_id=p["id"], updated_at=now())
        self.event(c, "change", f"בוצע במסגרת הרשאה מראש: {c['description']} (סכום {c['additional_amount']})",
                   "professional_confirmed", "permission " + p["id"])
        self.tables["customer_updates"].append({"id": str(uuid.uuid4()), "owner_id": c["owner_id"], "work_order_id": c["work_order_id"],
                                                "change_request_id": c["id"], "created_at": now(), "seen_at": None, "question": None,
                                                "question_at": None})
        return self.ok(200, True)

    def answer_request(self, b):
        """20270101090000_answer_request.sql: exactly what waits, all of it or nothing."""
        wo = self.by_id("work_orders", b["p_work_order"])
        cust = wo and self.by_id("customers", wo["customer_id"])
        shown = b["p_snapshot"]
        if not wo or wo["owner_id"] != b["p_owner"] or shown.get("work_order") != {k: wo[k] for k in ("title", "description", "address")} \
                or shown.get("customer") != {k: cust[k] for k in ("full_name", "phone", "address")}:
            raise Err(400, "P0001")
        job = lambda t: [r for r in self.tables[t] if r["work_order_id"] == wo["id"]]
        pending = lambda t: [r for r in job(t) if r["status"] == "pending"]
        visits = [a for a in job("appointments") if a["status"] == "proposed"] if wo["status"] in OPEN_WO else []
        if any(_dt(a["starts_at"]) <= datetime.now(timezone.utc) for a in visits):
            raise Err(400, "P0001")
        waiting = {("appointment", a["id"], a["version"]) for a in visits}
        waiting |= {("agreement", a["id"], a["version"]) for a in sorted(pending("work_agreements"), key=lambda r: r["version"])[-1:]}
        waiting |= {("permission", p["id"], p["version"]) for p in pending("permissions")
                    if not p["valid_until"] or _dt(p["valid_until"]) >= datetime.now(timezone.utc)}
        waiting |= {("change_request", c["id"], c["version"]) for c in pending("change_requests")}
        if not waiting or waiting != {(p["type"], p["id"], p["version"]) for p in b["p_parts"]}:
            raise Err(400, "P0001")
        before = {t: [dict(r) for r in rows] for t, rows in self.tables.items()}
        order = ["agreement", "permission", "change_request", "appointment"]
        events, stamp = len(self.tables["work_events"]), now()  # one transaction: its events carry one time
        try:
            for i, p in enumerate(sorted(b["p_parts"], key=lambda p: (order.index(p["type"]), p["id"]))):
                agr = next((a for a in job("work_agreements") if a["status"] == "approved"), None)
                agreed = (agr["total_amount"] if agr else Decimal(0)) + sum(
                    (c["additional_amount"] for c in job("change_requests") if c["status"] in ("approved", "pre_approved")), Decimal(0))
                agreed = str(agreed.quantize(CENT))
                if i == 0 and shown.get("agreed_total") != agreed:
                    raise Err(400, "P0001")
                if p["type"] == "appointment":
                    rows = [a for a in visits if a["id"] == p["id"]]
                    self.patch("appointments", "service", rows, {"status": "confirmed" if b["p_decision"] == "approved" else "declined",
                                                                 "responded_by": b["p_token"], "response_note": None, "requested_starts_at": None})
                else:
                    col = {"agreement": "agreement_id", "permission": "permission_id", "change_request": "change_request_id"}[p["type"]]
                    self.post("approvals", "service", None, {"owner_id": b["p_owner"], "work_order_id": wo["id"], col: p["id"], "approval_type": p["type"],
                              "decision": b["p_decision"], "customer_identity_reference": b["p_token"], "request_version": p["version"],
                              "snapshot": {**shown, "agreed_total": agreed}})
        except Err:
            for t, rows in before.items():
                self.tables[t][:] = rows
            raise
        for e in self.tables["work_events"][events:]:
            e["created_at"] = stamp
        return True

    # ---- rest ----
    def by_id(self, table, id):
        return next((r for r in self.tables[table] if r["id"] == id), None)

    def event(self, row, etype, desc, source, ref):
        self.tables["work_events"].append({
            "id": str(uuid.uuid4()), "owner_id": row["owner_id"], "work_order_id": row["work_order_id"], "event_type": etype,
            "description": desc, "source_type": source, "source_reference": ref, "visibility": "customer", "created_by": None,
            "corrects_event_id": None, "created_at": now()})

    def rest(self, method, table, params, body, role, sub):
        op = {"GET": "select", "POST": "insert", "PATCH": "update"}.get(method)
        if op is None:
            return httpx.Response(405)
        if role == "user" and op not in GRANTS.get(table, set()):
            raise Err(403, "42501")
        if role == "service" and table in ("reminders", "appointment_reminder_prefs", "calendar_connections", "calendar_oauth_states", "calendar_jobs"):
            raise Err(403, "42501")  # no table privilege at all: only claim_reminders / finish_reminder
        if table == "appointment_events" and op != "select":
            raise Err(403, "42501")  # written by the trigger only
        owner_col = "id" if table == "profiles" else "owner_id"
        visible = self.tables[table] if role == "service" or table == "app_settings" else [r for r in self.tables[table] if r[owner_col] == sub]
        if op == "select" and table == "calendar_connections" and not set(params.get("select", "token_encrypted").split(",")) <= {
                "owner_id", "status", "connected_at", "last_error"}:
            raise Err(403, "42501")  # column grant: the token is never selectable by a user
        if op == "select":
            rows = self.page(self.filter(visible, params), params)
            cols = params.get("select", "")
            if re.fullmatch(r"[a-z_]+(,[a-z_]+)*", cols):  # a plain column list is honoured, so a test sees exactly what the API asked for
                rows = [{c: r[c] for c in cols.split(",")} for r in rows]
            return self.ok(200, rows)
        if op == "insert":
            return self.ok(201, [self.post(table, role, sub, body)])
        if self.before_patch:
            self.before_patch(table, params)
        return self.ok(200, self.patch(table, role, self.filter(visible, params), body))

    def filter(self, rows, params):
        for k, v in params.items():
            if k in ("order", "limit", "offset", "select"):
                continue
            if k == "and":  # (col.gte.X,col.lt.Y) on one datetime column
                for part in v[1:-1].split(","):
                    col, op, val = part.split(".", 2)
                    rows = [r for r in rows if (_dt(r[col]) >= _dt(val) if op == "gte" else _dt(r[col]) < _dt(val))]
                continue
            if v == "not.is.null":
                rows = [r for r in rows if r.get(k) is not None]
                continue
            if v.startswith("in.("):
                rows = [r for r in rows if str(r.get(k)) in v[4:-1].split(",")]
                continue
            assert (v.startswith("eq.") or v == "is.null") and "," not in k, f"unexpected filter {k}={v}"
            rows = [r for r in rows if (r.get(k) is None) == (v == "is.null") and (v == "is.null" or str(r.get(k)) == v[3:])]
        return rows

    def page(self, rows, params):
        for key in reversed(params.get("order", "").split(",")) if "order" in params else []:
            col, _, d = key.partition(".")
            rows = sorted(rows, key=lambda r: r[col], reverse=d == "desc")
        off, lim = int(params.get("offset", 0)), min(int(params.get("limit", MAX_ROWS)), MAX_ROWS)  # PostgREST max_rows
        return rows[off:off + lim]

    def exists(self, table, id, **match):
        return any(r["id"] == id and all(r[k] == v for k, v in match.items()) for r in self.tables[table])

    def post(self, table, role, sub, body):
        if role == "user" and set(body) - INSERT_COLS[table]:
            raise Err(400, "PGRST204")
        if any(body.get(c) is None for c in NOT_NULL.get(table, ())):
            raise Err(400, "23502")
        if role == "user":
            if body.get("owner_id", body.get("id")) != sub:
                raise Err(403, "42501")  # RLS with check
        body = {k: Decimal(str(v)) if k in AMOUNTS and v is not None else v for k, v in body.items()}
        row = {"id": str(uuid.uuid4()), "created_at": now(), **body}
        getattr(self, "new_" + table)(row, role, sub)
        self.tables[table].append(row)
        return row

    def wo_fk(self, row):
        if not any(w["id"] == row["work_order_id"] and w["owner_id"] == row["owner_id"] for w in self.tables["work_orders"]):
            raise Err(409, "23503")

    def new_profiles(self, row, role, sub):
        row.update(id=row["id"], updated_at=now())
        if any(r["id"] == row["id"] for r in self.tables["profiles"]):
            raise Err(409, "23505")
        row.update({"phone": None, "business_name": None, "vat_mode": "add", "diagnosis_enabled": False, "a11y_contact_name": None, "a11y_contact_phone": None, "a11y_contact_email": None, "website": None, "owner_email": None, "news_seen_at": None, **row})
        if row["vat_mode"] not in ("add", "exempt"):
            raise Err(400, "23514")

    def new_customers(self, row, role, sub):
        if not any(p["id"] == row["owner_id"] for p in self.tables["profiles"]):
            raise Err(409, "23503")
        row.update({"email": None, "updated_at": now(), **row})

    def new_work_orders(self, row, role, sub):
        if not any(c["id"] == row["customer_id"] and c["owner_id"] == row["owner_id"] for c in self.tables["customers"]):
            raise Err(409, "23503")  # composite FK
        row.update({"description": None, "address": None, "status": "draft", "opened_at": None, "completed_at": None,
                    "updated_at": now(), **row})
        if row["status"] != "draft":
            row["opened_at"] = now()

    def binding_insert(self, row, role):
        self.wo_fk(row)
        if role == "user" and row.get("status", "draft") not in ("draft", "pending"):
            raise Err(403, "42501")
        row.setdefault("status", "draft")

    def money(self, row, old, table):
        """The money_rules trigger: subtotal, VAT, total and has_unknown are calculated here, never taken from the client."""
        agr = table == "work_agreements"
        tc = "total_amount" if agr else "additional_amount"
        for k in ("items", "net_amount", "vat_rate", "subtotal", "vat_amount") + (("overrun_cap",) if agr else ()):
            row.setdefault(k, None)
        row.setdefault("add_vat", False)
        if agr:
            row.setdefault("is_estimate", False)
            row.setdefault("has_unknown", False)
        keys = ("items", "net_amount", "add_vat", tc, "is_estimate", "overrun_cap")
        derived = ("vat_rate", "subtotal", "vat_amount") + (("has_unknown",) if agr else ())
        if old is not None:
            if all(row.get(k) == old.get(k) for k in keys):
                row.update({k: old.get(k) for k in derived})
                return
            if (agr and old["status"] != "draft") or (not agr and old["status"] not in ("draft", "pending")):
                return  # frozen: the freeze rules refuse the edit
        items, net, unknown = row["items"], row["net_amount"], False
        if items is not None and net is not None:
            raise Err(400, "23514")
        if items is not None:
            if not isinstance(items, list) or not 1 <= len(items) <= 50:
                raise Err(400, "23514")
            sub = Decimal(0)
            for it in items:
                if not isinstance(it, dict) or set(it) != {"kind", "description", "amount"} or it["kind"] not in KINDS \
                        or not isinstance(it["description"], str) or not 1 <= len(it["description"].strip()) <= 200:
                    raise Err(400, "23514")
                a = it["amount"]
                if a is None:
                    if not row["is_estimate"]:
                        raise Err(400, "23514")
                    unknown = True
                elif not isinstance(a, str) or not re.fullmatch(r"[0-9]{1,10}(\.[0-9]{1,2})?", a):
                    raise Err(400, "23514")
                else:
                    sub += Decimal(a)
        elif net is not None:
            if net < 0:
                raise Err(400, "23514")
            sub = net
        else:
            sub = row.get(tc)
            if sub is not None and row["add_vat"]:
                raise Err(400, "23514")
        if sub is None:
            raise Err(400, "23502")
        rate = None
        if row["add_vat"]:
            rate = (old.get("vat_rate") if old else None) or self.tables["app_settings"][0]["vat_rate"]
        vat = (sub * (rate or 0) / 100).quantize(CENT, ROUND_HALF_UP)
        if sub + vat >= 10**10:
            raise Err(400, "22003")
        row.update(vat_rate=rate, subtotal=sub.quantize(CENT), vat_amount=vat, **{tc: (sub + vat).quantize(CENT)})
        if agr:
            row["has_unknown"] = unknown

    def new_work_agreements(self, row, role, sub):
        self.binding_insert(row, role)
        self.money(row, None, "work_agreements")
        row.setdefault("currency", "ILS")
        cap = row["overrun_cap"]
        if row["total_amount"] < 0 or not row["terms"].strip() or (cap is not None and (cap <= 0 or row["currency"] != "ILS")):
            raise Err(400, "23514")
        mine = [a["version"] for a in self.tables["work_agreements"] if a["work_order_id"] == row["work_order_id"]]
        row.update({"currency": "ILS", **row, "version": max(mine, default=0) + 1})  # agreement_version trigger

    def new_permissions(self, row, role, sub):
        self.binding_insert(row, role)
        if row["maximum_amount"] <= 0 or not row["permitted_scope"].strip():
            raise Err(400, "23514")
        row.update({"permission_type": "additional_work", "conditions": None, "valid_until": None, "agreement_id": None, **row,
                    "approved_at": None, "version": 1})

    def new_change_requests(self, row, role, sub):
        self.wo_fk(row)
        if role == "user" and row.get("status", "draft") not in ("draft", "pending"):
            raise Err(403, "42501")
        row.setdefault("additional_amount", Decimal(0))
        self.money(row, None, "change_requests")
        if row["additional_amount"] < 0 or not row["description"].strip():
            raise Err(400, "23514")
        row.update({"additional_time": None, "status": "draft", **row, "version": 1, "covered_by_permission_id": None, "updated_at": now()})

    def new_work_events(self, row, role, sub):
        if role == "user" and (row.get("created_by") != sub or row["event_type"] == "approval"
                               or row["source_type"] == "customer_approved" or row["event_type"] == "appointment"
                               or (row.get("source_reference") or "").lower().startswith(("permission ", "appointment "))):
            raise Err(403, "42501")
        row.update({"source_reference": None, "visibility": "customer", "created_by": None, "corrects_event_id": None, **row})
        if row["event_type"] not in EVENT_TYPES or row["source_type"] not in SOURCES or not row["description"].strip():
            raise Err(400, "23514")
        if row["visibility"] not in ("customer", "internal") or (row["visibility"] == "internal" and row["event_type"] not in ("system", "file")):
            raise Err(400, "23514")
        if (row["event_type"] == "correction") != (row["corrects_event_id"] is not None):
            raise Err(400, "23514")
        self.wo_fk(row)
        if row["source_reference"] == "feedback" and any(e["work_order_id"] == row["work_order_id"] and e["source_reference"] == "feedback" for e in self.tables["work_events"]):
            raise Err(409, "23505")  # work_events_one_feedback
        if row["corrects_event_id"] and not self.exists("work_events", row["corrects_event_id"], work_order_id=row["work_order_id"], owner_id=row["owner_id"]):
            raise Err(409, "23503")

    def new_attachments(self, row, role, sub):
        row.update({"event_id": None, "transcription_text": None, **row})
        if not re.fullmatch(f"{row['owner_id']}/{row['work_order_id']}/{UID}(\\.[a-z0-9]{{1,5}})?", row["storage_path"]):
            raise Err(400, "23514")
        if any(a["storage_path"] == row["storage_path"] for a in self.tables["attachments"]):
            raise Err(409, "23505")
        self.wo_fk(row)
        if row["event_id"] and not self.exists("work_events", row["event_id"], work_order_id=row["work_order_id"], owner_id=row["owner_id"]):
            raise Err(409, "23503")

    def new_ai_tasks(self, row, role, sub):
        row.update({"work_order_id": None, "input_reference": None, "result": None, "confidence": None, "status": "pending", "rev": 1, "expires_at": None, **row})
        if row["status"] not in ("pending", "completed", "failed", "needs_clarification", "confirmed", "dismissed"):
            raise Err(400, "23514")
        if row["work_order_id"]:
            self.wo_fk(row)

    def new_news_seen(self, row, role, sub):
        if not self.exists("work_events", row["event_id"], owner_id=row["owner_id"]):
            raise Err(403, "42501")  # the policy: only an event of the same owner
        if any(r["owner_id"] == row["owner_id"] and r["event_id"] == row["event_id"] for r in self.tables["news_seen"]):
            raise Err(409, "23505")

    def new_push_subscriptions(self, row, role, sub):
        if not row["endpoint"].startswith("https://") or not re.fullmatch("[0-9a-f]{64}", row["endpoint_hash"]):
            raise Err(400, "23514")
        if any(r["endpoint_hash"] == row["endpoint_hash"] for r in self.tables["push_subscriptions"]):
            raise Err(409, "23505")
        row.update({"disabled_at": None, **row})

    def _after_update(self, table, old, row):
        """The customer app's triggers: a dead or turned-off subscription goes; a new phone revokes that customer's links."""
        gone = set()
        if table == "portal_tokens" and row.get("revoked_at"):
            gone.add(row["id"])
            if row.get("kind") == "member":
                for t in self.tables["portal_tokens"]:
                    if t.get("member_id") == row["id"] and t["revoked_at"] is None:
                        t["revoked_at"] = row["revoked_at"]
                        gone.add(t["id"])
        if table == "customer_push_subscriptions" and row.get("disabled_at"):
            gone.add(row["token_id"])
        if table == "customers" and old["phone"] != row["phone"]:
            jobs = {w["id"] for w in self.tables["work_orders"] if w["customer_id"] == row["id"]}
            for t in self.tables["portal_tokens"]:
                if (t["work_order_id"] in jobs or t.get("customer_id") == row["id"]) and t["revoked_at"] is None:
                    t["revoked_at"] = datetime.now(timezone.utc).isoformat()
                    gone.add(t["id"])
                    if t.get("kind") == "member":  # the database's second trigger
                        for a in self.tables["portal_tokens"]:
                            if a.get("member_id") == t["id"] and a["revoked_at"] is None:
                                a["revoked_at"] = t["revoked_at"]
                                gone.add(a["id"])
        if gone:
            self.tables["customer_push_subscriptions"][:] = [s for s in self.tables["customer_push_subscriptions"] if s["token_id"] not in gone]

    def new_customer_push_subscriptions(self, row, role, sub):
        if not any(t["id"] == row["token_id"] for t in self.tables["portal_tokens"]):
            raise Err(409, "23503")
        if any(r["token_id"] == row["token_id"] for r in self.tables["customer_push_subscriptions"]):
            raise Err(409, "23505")
        row.update({"disabled_at": None, **row})

    def new_notifications(self, row, role, sub):
        row.update({"status": "pending", "sent_at": None, **row})
        if row["status"] not in ("pending", "manual_copy", "sent", "failed"):
            raise Err(400, "23514")
        self.wo_fk(row)

    def new_audit_log(self, row, role, sub):
        row.setdefault("work_order_id", None)
        if row["actor"] not in ("professional", "customer", "system") or not any(p["id"] == row["owner_id"] for p in self.tables["profiles"]):
            raise Err(400, "23514")
        if row["work_order_id"]:
            self.wo_fk(row)
        row.setdefault("details", {})

    def new_portal_tokens(self, row, role, sub):
        if not re.fullmatch("[0-9a-f]{64}", row["token_hash"]):
            raise Err(400, "23514")
        if any(t["token_hash"] == row["token_hash"] for t in self.tables["portal_tokens"]):
            raise Err(409, "23505")
        row.update({"revoked_at": None, "last_used_at": None, "kind": "link", "work_order_id": None, "customer_id": None, "member_id": None, **row})
        job, cust = row["work_order_id"], row["customer_id"]
        if (row["kind"] in ("link", "app")) != (job is not None and cust is None) or (row["kind"] in ("invite", "member")) != (cust is not None and job is None) \
                or (row["member_id"] and row["kind"] != "app"):
            raise Err(400, "23514")
        if job:
            self.wo_fk(row)
        elif not self.exists("customers", cust, owner_id=row["owner_id"]):
            raise Err(409, "23503")

    def new_approvals(self, row, role, sub):
        """apply_approval trigger: exact version, pending only, snapshot, status change, event."""
        table, col = TARGET[row["approval_type"]]
        target = self.by_id(table, row[col])
        if not target or target["work_order_id"] != row["work_order_id"] or target["owner_id"] != row["owner_id"]:
            raise Err(409, "23503")
        if target["status"] != "pending" or target["version"] != row["request_version"]:
            raise Err(400, "P0001")
        wo = self.by_id("work_orders", row["work_order_id"])
        cust = self.by_id("customers", wo["customer_id"])
        shown = {"customer": {k: cust[k] for k in ("full_name", "phone", "address")},
                 "work_order": {k: wo[k] for k in ("title", "description", "address")}}
        agr = next((a for a in self.tables["work_agreements"] if a["work_order_id"] == wo["id"] and a["status"] == "approved"), None)
        agreed = (agr["total_amount"] if agr else Decimal(0)) + sum(
            (c["additional_amount"] for c in self.tables["change_requests"]
             if c["work_order_id"] == wo["id"] and c["status"] in ("approved", "pre_approved")), Decimal(0))
        shown["agreed_total"] = str(agreed.quantize(Decimal("0.01")))
        got = row.get("snapshot") or {}  # the trigger's M1 check: what was shown must equal the locked rows
        if not isinstance(got, dict) or any(got.get(k) != v for k, v in shown.items()):
            raise Err(400, "P0001")
        row["snapshot"] = {"target": target, **shown}
        d = row["decision"]
        if table == "work_agreements":
            if d == "approved":
                if any(a["work_order_id"] == target["work_order_id"] and a["status"] == "approved" and a["version"] > target["version"]
                       for a in self.tables[table]):
                    raise Err(400, "P0001")
                for a in self.tables[table]:
                    if a["work_order_id"] == target["work_order_id"] and a["id"] != target["id"] and (
                            a["status"] == "approved" or (a["status"] == "pending" and a["version"] < target["version"])):
                        a["status"] = "superseded"
                for x in self.tables["permissions"]:
                    if x["work_order_id"] == target["work_order_id"] and x.get("agreement_id") and x["status"] == "approved":
                        x["status"] = "revoked"
                if target.get("overrun_cap") is not None:
                    self.tables["permissions"].append({
                        "id": str(uuid.uuid4()), "owner_id": target["owner_id"], "work_order_id": target["work_order_id"],
                        "agreement_id": target["id"], "permission_type": "additional_work", "maximum_amount": target["overrun_cap"],
                        "permitted_scope": "חריגה שסוכמה בהערכה",
                        "conditions": None, "valid_until": None, "approved_at": now(),
                        "status": "approved", "version": 1, "created_at": now()})
        if table == "permissions":
            target["approved_at"] = now() if d == "approved" else None
        target["status"] = d
        if table == "change_requests":
            target["updated_at"] = now()
        row.setdefault("approved_at", now())
        m = lambda v: str(Decimal(str(v)).quantize(CENT))  # numeric(12,2) prints two decimals
        if table == "change_requests":
            label, amount = target["description"], "סכום " + m(target["additional_amount"])
        elif table == "work_agreements":
            label, amount = target["terms"], f"סכום {m(target['total_amount'])} {target['currency']}"
            if target.get("overrun_cap") is not None:
                amount += " כולל חריגה מוסכמת עד " + m(target["overrun_cap"])
            if target.get("has_unknown"):
                amount += " (הערכה חלקית, יש פריט שמחירו עוד לא ידוע)"
        else:
            label, amount = target["permitted_scope"], "תקרה " + m(target["maximum_amount"])
        self.event(row, "approval", ("הלקוח אישר: " if d == "approved" else "הלקוח דחה: ") + f"{label} ({amount})", "customer_approved",
                   f"{row['approval_type']} v{row['request_version']}")

    def patch(self, table, role, matched, body):
        if role == "user" and set(body) - UPDATE_COLS.get(table, set()):
            raise Err(400, "PGRST204")
        if role == "service" and table == "customer_updates" and set(body) - {"seen_at", "question", "question_at"}:
            raise Err(403, "42501")
        if role == "service" and table == "appointments" and set(body) - {"status", "requested_starts_at", "response_note", "responded_by"}:
            raise Err(403, "42501")
        body = {k: Decimal(str(v)) if k in AMOUNTS and v is not None else v for k, v in body.items()}
        for r in matched:
            new = {**r, **body}
            if table in ("work_agreements", "change_requests"):
                self.money(new, r, table)
            if table == "customer_updates":
                self.upd_customer_updates(new, r)
            if table == "appointments":
                self.upd_appointments(new, r, role)
            elif role == "user":
                getattr(self, "upd_" + table, lambda *a: None)(new, r)
            if "updated_at" in r:
                new["updated_at"] = now()
            before = dict(r)
            r.update(new)
            self._after_update(table, before, r)
            if table == "appointments":
                self.appt_log(before, r)
            if table == "appointment_reminder_prefs" and (before["day_before"], before["hours_before"]) != (r["day_before"], r["hours_before"]):
                self.enqueue_times(self.by_id("appointments", r["appointment_id"]), r)
        return matched

    def upd_customer_updates(self, new, old):
        """Both fields are written once, by the database clock; asking adds a customer-visible event."""
        if (old["seen_at"] is not None and new["seen_at"] != old["seen_at"]) or (old["question"] is not None and new["question"] != old["question"]):
            raise Err(403, "42501")
        new["seen_at"] = now() if old["seen_at"] is None and new["seen_at"] is not None else old["seen_at"]
        new["question_at"] = old["question_at"]
        if old["question"] is None and new["question"] is not None:
            if not 1 <= len(new["question"].strip()) <= 1000:
                raise Err(400, "23514")
            new["question_at"] = now()
            self.event(new, "customer_communication", "שאלת לקוח על עדכון: " + new["question"], "original", None)

    def upd_work_orders(self, new, old):
        if new["status"] != "draft" and not old["opened_at"]:
            new["opened_at"] = now()

    def frozen_and_status(self, new, old, allowed):
        if old["status"] != "draft" and {k: v for k, v in new.items() if k not in ("status", "approved_at")} != \
                {k: v for k, v in old.items() if k not in ("status", "approved_at")}:
            raise Err(403, "42501")  # frozen after draft
        if new["status"] != old["status"] and (old["status"], new["status"]) not in allowed:
            raise Err(403, "42501")  # only the portal decides

    def upd_work_agreements(self, new, old):
        self.frozen_and_status(new, old, {("draft", "pending"), ("pending", "superseded")})

    def upd_permissions(self, new, old):
        self.frozen_and_status(new, old, {("draft", "pending"), *(((s, "revoked") for s in ("draft", "pending", "approved", "rejected", "revoked")))})
        new["approved_at"] = old["approved_at"]

    def upd_change_requests(self, new, old):
        if any(new.get(k) != old.get(k) for k in ("description", "additional_amount", "additional_time", "items", "net_amount", "add_vat")):
            if old["status"] in ("approved", "rejected", "pre_approved", "cancelled"):
                raise Err(403, "42501")
            new.update(version=old["version"] + 1, status="draft", covered_by_permission_id=None)
            return
        new["version"] = old["version"]
        if (new["status"] != old["status"] and not (old["status"] in ("draft", "pending") and new["status"] in ("draft", "pending", "cancelled"))) \
                or new["covered_by_permission_id"] != old["covered_by_permission_id"]:
            raise Err(403, "42501")

    # ---- appointments: the appointment_rules and appointment_log triggers ----
    def new_appointments(self, row, role, sub):
        if role == "service":
            raise Err(403, "42501")  # no insert grant for the portal
        wo = self.by_id("work_orders", row["work_order_id"])
        if wo and wo["owner_id"] == row["owner_id"]:
            if wo["status"] not in OPEN_WO:
                raise Err(400, "P0001")
        starts = _dt(row["starts_at"])
        if starts <= datetime.now(timezone.utc) or starts > datetime.now(timezone.utc) + timedelta(days=730) or starts.second or starts.microsecond:
            raise Err(400, "23514")
        cust = self.by_id("customers", wo["customer_id"]) if wo else None
        row["location"] = ((wo["address"] or "").strip() or cust["address"]) if wo and cust else None
        row.update(kind=row["kind"], starts_at=_iso(starts), duration_minutes=row.get("duration_minutes", 60), note=row.get("note"),
                   net_amount=row.get("net_amount"), add_vat=row.get("add_vat", False), status="proposed", version=1, last_actor="professional",
                   confirmed_starts_at=None, requested_starts_at=None, response_note=None, responded_by=None, vat_rate=None, fee_total=None,
                   updated_at=now())
        net = row["net_amount"]
        if net is not None and row["kind"] == "diagnosis":
            rate = self.tables["app_settings"][0]["vat_rate"] if row["add_vat"] else None
            row["vat_rate"] = rate
            row["fee_total"] = (net + (net * (rate or 0) / 100).quantize(CENT, ROUND_HALF_UP)).quantize(CENT)
            if row["fee_total"] >= 10**10:
                raise Err(400, "22003")
        if row["kind"] not in ("diagnosis", "work") or not 15 <= row["duration_minutes"] <= 720 \
                or (row["note"] is not None and not 1 <= len(row["note"].strip()) <= 300) \
                or (net is not None and (net <= 0 or net.is_nan())) or (row["kind"] != "diagnosis" and (net is not None or row["add_vat"])) \
                or (net is None and row["add_vat"]):
            raise Err(400, "23514")
        self.wo_fk(row)
        self.appt_log(None, row)

    def upd_appointments(self, new, old, role):
        pro = role == "user"
        new["starts_at"] = _iso(_dt(new["starts_at"]))
        for k in ("version", "last_actor", "confirmed_starts_at") + (("requested_starts_at", "response_note", "responded_by") if pro else ()):
            new[k] = old[k]
        if not pro and new["starts_at"] != old["starts_at"]:
            raise Err(403, "42501")
        cols = ("starts_at", "status", "requested_starts_at", "response_note", "responded_by")
        if all(new[k] == old[k] for k in cols):
            return
        if old["status"] == "cancelled":
            raise Err(403, "42501")
        now_ = datetime.now(timezone.utc)
        if pro and new["status"] != old["status"]:
            if new["status"] != "cancelled" or new["starts_at"] != old["starts_at"]:
                raise Err(403, "42501")
            new.update(confirmed_starts_at=None, version=old["version"] + 1, last_actor="professional")
            return
        wo = self.by_id("work_orders", new["work_order_id"])
        if wo["status"] not in OPEN_WO:
            raise Err(400, "P0001")
        if pro:
            starts = _dt(new["starts_at"])
            if starts <= now_ or starts > now_ + timedelta(days=730) or starts.second or starts.microsecond:
                raise Err(400, "23514")
            new.update(version=old["version"] + 1, last_actor="professional")
            conf = old["confirmed_starts_at"] and _dt(old["confirmed_starts_at"])
            if old["status"] == "confirmed" and conf <= starts <= conf + timedelta(minutes=30):
                new["status"] = "confirmed"
            else:
                new.update(status="proposed", confirmed_starts_at=None, requested_starts_at=None, response_note=None, responded_by=None)
            return
        allowed = {"proposed": {"confirmed", "declined", "change_requested"}, "confirmed": {"declined", "change_requested"}}
        if new["status"] == old["status"] or new["status"] not in allowed.get(old["status"], set()):
            raise Err(403, "42501")
        if _dt(old["starts_at"]) <= now_:
            raise Err(400, "P0001")
        if not (new["responded_by"] or "").strip():
            raise Err(400, "23514")
        req = new["requested_starts_at"]
        if req is not None:
            new["requested_starts_at"] = req = _iso(_dt(req))
            if new["status"] != "change_requested" or _dt(req) <= now_ or _dt(req) > now_ + timedelta(days=730)                     or _dt(req).second or _dt(req).microsecond:
                raise Err(400, "23514")
        if new["status"] == "change_requested" and req is None and new["response_note"] is None:
            raise Err(400, "23514")
        if new["response_note"] is not None and not 1 <= len(new["response_note"].strip()) <= 500:
            raise Err(400, "23514")
        new.update(confirmed_starts_at=old["starts_at"] if new["status"] == "confirmed" else None, version=old["version"] + 1, last_actor="customer")

    def appt_log(self, old, new):
        """The security definer trigger: history row and the customer-visible event, same wording as the migration."""
        if old is not None and new["version"] == old["version"]:
            return
        k = "ביקור אבחון" if new["kind"] == "diagnosis" else "ביקור לעבודה"
        at, prev = _il(new["starts_at"]), old and _il(old["starts_at"])
        if old is None:
            action = "created"
        else:
            action = {"cancelled": "cancelled", "declined": "declined", "change_requested": "change_requested"}.get(
                new["status"], ("confirmed" if old["status"] != "confirmed" else "delayed" if _dt(new["starts_at"]) > _dt(old["starts_at"]) else "rescheduled")
                if new["status"] == "confirmed" else "rescheduled")
        note = new["response_note"] if new["last_actor"] == "customer" else new["note"]
        d = {"created": f"נקבע {k} ל-{at} (ממתין לאישור הלקוח)",
             "rescheduled": f"מועד {k} עודכן מ-{prev} ל-{at}" + (" (ממתין לאישור הלקוח)" if new["status"] == "proposed"
                                                                    else " (בתוך חצי שעה מהמועד שאושר, ללא אישור חדש)"),
             "delayed": f"{k} התעכב מ-{prev} ל-{at} (בתוך חצי שעה מהמועד שאושר, ללא אישור חדש)",
             "cancelled": f"בעל המקצוע ביטל את {k} שנקבע ל-{at}", "confirmed": f"הלקוח אישר {k} ל-{at}",
             "declined": f"הלקוח דחה {k} שנקבע ל-{at}",
             "change_requested": f"הלקוח ביקש מועד אחר ל{k} שנקבע ל-{at}"
             + (f" (מועד מבוקש: {_il(new['requested_starts_at'])})" if new["requested_starts_at"] else "")}[action]
        if action in ("created", "confirmed") and new["fee_total"] is not None:
            d += f". עלות ביקור {new['fee_total']}" + (' כולל מע"מ' if new["add_vat"] else "") + ", לא מקוזזת ממחיר העבודה"
        self.tables["appointment_events"].append({
            "id": str(uuid.uuid4()), "appointment_id": new["id"], "owner_id": new["owner_id"], "work_order_id": new["work_order_id"],
            "version": new["version"], "actor": new["last_actor"], "action": action, "starts_at": new["starts_at"],
            "previous_starts_at": old and old["starts_at"], "note": note,
            "customer_identity_reference": new["responded_by"] if new["last_actor"] == "customer" else None,
            "snapshot": {"kind": new["kind"], "starts_at": new["starts_at"], "duration_minutes": new["duration_minutes"], "location": new["location"],
                         "status": new["status"], "requested_starts_at": new["requested_starts_at"],
                         "fee": {"net_amount": new["net_amount"], "vat_rate": new["vat_rate"], "total": new["fee_total"]}},
            "created_at": now()})
        self.event(new, "appointment", d, "professional_confirmed" if new["last_actor"] == "professional"
                   else "customer_approved" if action == "confirmed" else "original", f"appointment {new['id']} v{new['version']}")
        if old is not None:
            self.appt_reminders(new, old["status"])
        self.cal_enqueue(new, "delete" if new["status"] in ("cancelled", "declined") else "upsert")

    # ---- reminders: the appointment_reminders trigger, claim_reminders and finish_reminder (a port, one connection) ----
    def new_appointment_reminder_prefs(self, row, role, sub):
        row.pop("id", None)
        a = self.by_id("appointments", row["appointment_id"])
        if not a or a["work_order_id"] != row["work_order_id"] or a["owner_id"] != row["owner_id"]:
            raise Err(409, "23503")
        if any(p["appointment_id"] == row["appointment_id"] for p in self.tables["appointment_reminder_prefs"]):
            raise Err(409, "23505")
        row.setdefault("day_before", True)
        row.setdefault("hours_before", 3)
        if not isinstance(row["day_before"], bool) or (row["hours_before"] is not None and not 1 <= row["hours_before"] <= 23):
            raise Err(400, "23514")
        row["updated_at"] = now()
        self.tables["appointment_reminder_prefs"].append(row)  # the trigger reads it
        self.enqueue_times(a, row)
        self.tables["appointment_reminder_prefs"].remove(row)  # post() appends it again
        self.cal_prefs(a)

    def upd_appointment_reminder_prefs(self, new, old):
        if not isinstance(new["day_before"], bool) or (new["hours_before"] is not None and not 1 <= new["hours_before"] <= 23):
            raise Err(400, "23514")
        if (new["day_before"], new["hours_before"]) != (old["day_before"], old["hours_before"]):
            self.cal_prefs(self.by_id("appointments", new["appointment_id"]))

    def cal_prefs(self, a):
        if a["status"] not in ("cancelled", "declined"):
            self.cal_enqueue(a, "upsert")

    def _add_reminder(self, a, audience, channel, kind, send_at):
        key = (a["id"], a["version"], audience, channel, kind)
        if kind in ("day_before", "hours_before") and any(
                (r["appointment_id"], r["audience"], r["channel"], r["kind"], r["starts_at"]) == (a["id"], audience, channel, kind, a["starts_at"])
                and r["status"] in ("sending", "sent", "unknown") for r in self.tables["reminders"]):
            return  # already sent for this appointment time, whatever the version or the hours setting
        if any((r["appointment_id"], r["appointment_version"], r["audience"], r["channel"], r["kind"]) == key and r["status"] != "cancelled"
               for r in self.tables["reminders"]):
            return  # the partial unique index: on conflict do nothing
        self.tables["reminders"].append({
            "id": str(uuid.uuid4()), "owner_id": a["owner_id"], "work_order_id": a["work_order_id"], "appointment_id": a["id"],
            "appointment_version": a["version"], "starts_at": a["starts_at"], "audience": audience, "channel": channel, "kind": kind, "send_at": _iso(send_at),
            "status": "pending", "attempts": 0, "claimed_at": None, "finished_at": None, "provider_message_id": None, "simulated": False,
            "error_code": None, "created_at": now()})

    def _cancel(self, pred):
        for r in self.tables["reminders"]:
            if r["status"] == "pending" and pred(r):
                r.update(status="cancelled", finished_at=now())

    def enqueue_times(self, a, prefs=None):
        self._cancel(lambda r: r["appointment_id"] == a["id"] and r["kind"] in ("day_before", "hours_before"))
        if a["status"] != "confirmed":
            return
        prefs = prefs or next((p for p in self.tables["appointment_reminder_prefs"] if p["appointment_id"] == a["id"]), None)
        day, hrs = (prefs["day_before"], prefs["hours_before"]) if prefs else (True, 3)
        starts, t_now = _dt(a["starts_at"]), datetime.now(timezone.utc)
        h = _shift(starts - timedelta(hours=hrs)) if hrs is not None else None
        d = _shift(_from_local(_dt(starts) + timedelta(hours=_off(starts)) - timedelta(days=1))) if day else None
        if d is not None and (d <= t_now or d == h):
            d = None
        if h is not None and h <= t_now:
            h = None
        for audience in ("professional", "customer"):
            for channel in ("sms", "email"):
                for kind, at in (("day_before", d), ("hours_before", h)):
                    if at is not None:
                        self._add_reminder(a, audience, channel, kind, at)

    def appt_reminders(self, a, old_status):
        self._cancel(lambda r: r["appointment_id"] == a["id"] and r["appointment_version"] < a["version"])
        self.enqueue_times(a)
        if a["status"] == "confirmed" and old_status != "confirmed":  # appointment_invite
            self._add_reminder(a, "customer", "email", "invite", datetime.now(timezone.utc))
        kind = ("cancelled" if a["status"] == "cancelled" else "changed") if a["last_actor"] == "professional" else "response"
        for channel in ("sms", "email"):
            self._add_reminder(a, "customer" if a["last_actor"] == "professional" else "professional", channel, kind, datetime.now(timezone.utc))

    def claim_reminders(self, limit):
        limit = min(max(limit if isinstance(limit, int) else 1, 1), 100)
        t_now = datetime.now(timezone.utc)
        for r in self.tables["reminders"]:
            if r["status"] == "sending" and _dt(r["claimed_at"]) < t_now - timedelta(minutes=10):
                r.update(status="unknown", error_code="lost", finished_at=now())
        quiet = _shift(t_now) != t_now
        out = []
        for r in sorted((r for r in self.tables["reminders"] if r["status"] == "pending" and _dt(r["send_at"]) <= t_now),
                        key=lambda r: (r["send_at"], r["id"]))[:500]:
            time_kind = r["kind"] in ("day_before", "hours_before")
            if quiet and time_kind:
                continue
            a = self.by_id("appointments", r["appointment_id"])
            wo = self.by_id("work_orders", a["work_order_id"])
            cu = self.by_id("customers", wo["customer_id"])
            pr = self.by_id("profiles", a["owner_id"])
            confirmed = a["owner_id"] not in self.auth_unconfirmed
            dest = {("customer", "sms"): cu["phone"], ("customer", "email"): cu.get("email"),
                    ("professional", "sms"): pr.get("phone"),
                    ("professional", "email"): self.auth_emails.get(a["owner_id"]) if confirmed else None}[(r["audience"], r["channel"])]
            dup = time_kind and any(x is not r and (x["appointment_id"], x["audience"], x["channel"], x["kind"], x["starts_at"])
                                    == (r["appointment_id"], r["audience"], r["channel"], r["kind"], r["starts_at"])
                                    and x["status"] in ("sending", "sent", "unknown") for x in self.tables["reminders"])
            contact = any(e["appointment_id"] == a["id"] and e["actor"] == "customer" for e in self.tables["appointment_events"])
            code = ("stale" if r["appointment_version"] != a["version"] else "not_confirmed" if time_kind and a["status"] != "confirmed"
                    else "started" if time_kind and _dt(a["starts_at"]) <= t_now else "work_order_closed" if time_kind and wo["status"] not in OPEN_WO
                    else "duplicate" if dup
                    else "no_contact" if r["audience"] == "customer" and not time_kind and not contact
                    else "started" if r["kind"] == "cancelled" and _dt(a["starts_at"]) <= t_now
                    else "late" if not time_kind and _dt(r["send_at"]) < t_now - timedelta(hours=12)
                    else "no_destination" if not (dest or "").strip() else None)
            if code:
                r.update(status="skipped", error_code=code, finished_at=now())
                continue
            r.update(status="sending", attempts=r["attempts"] + 1, claimed_at=now())
            out.append({"id": r["id"], "audience": r["audience"], "channel": r["channel"], "kind": r["kind"], "appointment_kind": a["kind"],
                        "appointment_status": a["status"], "local_starts_at": _il(a["starts_at"]), "destination": dest.strip(),
                        "business_name": (pr.get("business_name") or "").strip() or pr["full_name"], "professional_name": pr["full_name"], "professional_phone": pr.get("phone"),
                        "customer_name": cu["full_name"], "attempts": r["attempts"]})
            if len(out) >= limit:
                break
        return out

    def reminder_calendar(self, id):
        r = self.by_id("reminders", id)
        if not r or (r["status"], r["audience"], r["channel"]) != ("sending", "customer", "email") or r["kind"] not in ("invite", "changed", "cancelled"):
            return []
        a = self.by_id("appointments", r["appointment_id"])
        if a["version"] != r["appointment_version"] or (r["kind"] == "invite" and (a["status"] != "confirmed" or _dt(a["starts_at"]) <= datetime.now(timezone.utc))):
            return []
        return [{"appointment_id": a["id"], **{k: a[k] for k in ("version", "starts_at", "duration_minutes", "location", "updated_at")}}]

    def message_gate(self, b):
        r = self.by_id("reminders", b["p_id"])
        if not r or r["status"] != "sending":
            return "not_claimed"
        a = self.by_id("appointments", r["appointment_id"])
        c = self.by_id("customers", self.by_id("work_orders", a["work_order_id"])["customer_id"])
        if a["version"] != r["appointment_version"] or (a["status"] == "cancelled" and r["kind"] != "cancelled") or (c["phone"], c["full_name"]) == ("-", "לקוח שנמחק"):
            return "stale"
        dest = (r["channel"], b["p_dest_hash"])
        if dest in self.optouts:
            return "blocked"
        if sum(x["appointment_id"] == r["appointment_id"] and x["status"] in ("sent", "unknown") and not x["simulated"]
               for x in self.tables["reminders"]) >= b["p_per_appointment"]:
            return "cap_appointment"
        caps = ((f"msg:owner:{r['owner_id']}", b["p_per_owner"], "cap_owner"), (f"msg:{r['channel']}:{b['p_dest_hash']}", b["p_per_destination"], "cap_destination"),
                ("msg:all", b["p_global"], "cap_global"))
        for scope, limit, code in caps:
            if self.usage.get(scope, 0) >= limit:
                return code
        for scope, _, _ in caps:
            self.usage[scope] = self.usage.get(scope, 0) + 1
        if b["p_token_hash"]:
            self.unsubscribe_tokens.setdefault(b["p_token_hash"], dest)
        return "ok"

    def unsubscribe(self, token_hash):
        dest = self.unsubscribe_tokens.get(token_hash)
        if dest is None:
            return "unknown"
        already = dest in self.optouts
        self.optouts.add(dest)
        return "already" if already else "done"

    def finish_reminder(self, b):
        if b["p_result"] not in ("sent", "retry", "failed", "unknown", "skipped", "defer"):
            raise Err(400, "22023")
        r = self.by_id("reminders", b["p_id"])
        if not r or r["status"] != "sending":
            return False
        a = self.by_id("appointments", r["appointment_id"])
        newer = any((x["appointment_id"], x["audience"], x["channel"], x["kind"]) == (r["appointment_id"], r["audience"], r["channel"], r["kind"])
                    and x["appointment_version"] > r["appointment_version"] and x["status"] != "cancelled" for x in self.tables["reminders"])
        covered = r["kind"] == "day_before" and any(
            (x["appointment_id"], x["audience"], x["channel"], x["kind"]) == (r["appointment_id"], r["audience"], r["channel"], "hours_before")
            and x["status"] in ("pending", "sending", "sent") and _dt(x["send_at"]) <= _next_morning() for x in self.tables["reminders"])
        if b["p_result"] in ("retry", "defer") and (a["version"] != r["appointment_version"] or newer):
            r.update(status="cancelled", finished_at=now(), error_code=b["p_code"], simulated=bool(b["p_simulated"]))
        elif b["p_result"] == "defer" and not covered and _dt(r["starts_at"]) > _next_morning():
            r.update(status="pending", send_at=_iso(_next_morning()), claimed_at=None, attempts=r["attempts"] - 1, error_code=b["p_code"])
        elif b["p_result"] == "retry" and r["attempts"] < 3:
            r.update(status="pending", send_at=_iso(datetime.now(timezone.utc) + timedelta(minutes=5 * r["attempts"])), claimed_at=None,
                     error_code=b["p_code"], simulated=bool(b["p_simulated"]))
        else:
            sent = b["p_result"] == "sent"
            r.update(status={"sent": "sent", "unknown": "unknown", "skipped": "skipped", "defer": "skipped"}.get(b["p_result"], "failed"), finished_at=now(),
                     provider_message_id=b["p_provider_id"] if sent else None, error_code=None if sent else b["p_code"],
                     simulated=bool(b["p_simulated"]))
        return True

    # ---- calendar (round 4): a port of the migration's functions; one connection, so no locks ----
    def cal_conn(self, owner):
        return next((c for c in self.tables["calendar_connections"] if c["owner_id"] == owner), None)

    def cal_enqueue(self, a, action):
        c = self.cal_conn(a["owner_id"])
        if not c:
            return  # any connection counts: the claim skips a broken one
        for j in self.tables["calendar_jobs"]:
            if j["appointment_id"] == a["id"] and j["status"] == "pending":
                j.update(status="superseded", finished_at=now(), error_code="stale")
        self.tables["calendar_jobs"].append({
            "id": str(uuid.uuid4()), "owner_id": a["owner_id"], "work_order_id": a["work_order_id"], "appointment_id": a["id"],
            "appointment_version": a["version"], "action": action, "status": "pending", "attempts": 0, "next_attempt_at": now(),
            "claimed_at": None, "finished_at": None, "error_code": None, "created_at": now()})

    def cal_backfill(self, owner):
        rows = sorted((a for a in self.tables["appointments"] if a["owner_id"] == owner and _dt(a["starts_at"]) > datetime.now(timezone.utc)
                       and a["status"] in ("proposed", "confirmed", "change_requested")), key=lambda a: (a["starts_at"], a["id"]))[:500]
        for a in rows:
            self.cal_enqueue(a, "upsert")
        for a in self.tables["appointments"]:
            last = [j for j in self.tables["calendar_jobs"] if j["appointment_id"] == a["id"]][-1:]
            if (a["owner_id"] == owner and _dt(a["starts_at"]) > datetime.now(timezone.utc) and a["status"] in ("cancelled", "declined")
                    and last and (last[0]["status"], last[0]["error_code"]) == ("skipped", "reconnect")):
                self.cal_enqueue(a, "delete")

    def rpc_create_calendar_state(self, b):
        st = self.tables["calendar_oauth_states"]
        t = datetime.now(timezone.utc)
        mine = [x for x in st if x["owner_id"] == b["p_owner"] and not x["used_at"] and _dt(x["expires_at"]) > t]
        st[:] = [x for x in st if x["owner_id"] != b["p_owner"] or x in mine]
        for x in sorted(mine, key=lambda x: x["created_at"], reverse=True)[3:]:
            st.remove(x)
        if not re.fullmatch("[0-9a-f]{64}", b["p_hash"]):
            raise Err(400, "23514")
        st.append({"state_hash": b["p_hash"], "owner_id": b["p_owner"], "verifier_encrypted": b["p_verifier"], "created_at": now(),
                   "expires_at": _iso(t + timedelta(minutes=10)), "used_at": None})
        return True

    def rpc_consume_calendar_state(self, b):
        t = datetime.now(timezone.utc)
        for x in self.tables["calendar_oauth_states"]:
            if x["state_hash"] == b["p_hash"] and x["owner_id"] == b["p_owner"] and not x["used_at"] and _dt(x["expires_at"]) > t:
                x["used_at"] = now()
                return [{"verifier_encrypted": x["verifier_encrypted"]}]
        return []

    def rpc_save_calendar_connection(self, b):
        if not any(p["id"] == b["p_owner"] for p in self.tables["profiles"]):
            raise Err(409, "23503")
        if len(b["p_token"]) < 20:
            raise Err(400, "23514")
        c = self.cal_conn(b["p_owner"])
        if c is None:
            c = {"owner_id": b["p_owner"]}
            self.tables["calendar_connections"].append(c)
        c.update(status="active", token_encrypted=b["p_token"], calendar_id=b["p_calendar_id"], connected_at=now(), updated_at=now(), last_error=None)
        self.cal_backfill(b["p_owner"])
        return True

    def rpc_get_calendar_connection(self, b):
        c = self.cal_conn(b["p_owner"])
        return [{k: c[k] for k in ("status", "token_encrypted", "calendar_id")}] if c else []

    def rpc_set_calendar_state(self, b):
        c = self.cal_conn(b["p_owner"])
        if b["p_status"] not in (None, "active", "needs_reconnect"):
            raise Err(400, "22023")
        if c is None:
            return False
        old = c["calendar_id"]
        c["calendar_id"] = b["p_calendar_id"] or c["calendar_id"]
        c["status"] = b["p_status"] or c["status"]
        c["token_encrypted"] = b["p_token"] or c["token_encrypted"]
        c["last_error"] = None if b["p_status"] == "active" else b["p_code"] or c["last_error"]
        c["updated_at"] = now()
        if c["status"] == "needs_reconnect":
            for j in self.tables["calendar_jobs"]:
                if j["owner_id"] == b["p_owner"] and j["status"] == "pending":
                    j.update(status="skipped", finished_at=now(), error_code="reconnect")
        elif b["p_calendar_id"] and b["p_calendar_id"] != old:
            self.cal_backfill(b["p_owner"])
        return True

    def rpc_disconnect_calendar(self, b):
        c = self.cal_conn(b["p_owner"])
        if c:
            self.tables["calendar_connections"].remove(c)
        for j in self.tables["calendar_jobs"]:
            if j["owner_id"] == b["p_owner"] and j["status"] == "pending":
                j.update(status="skipped", finished_at=now(), error_code="disconnected")
        self.tables["calendar_oauth_states"][:] = [x for x in self.tables["calendar_oauth_states"] if x["owner_id"] != b["p_owner"]]
        return c is not None

    def rpc_claim_calendar_jobs(self, b):
        limit = min(max(b["p_limit"] if isinstance(b["p_limit"], int) else 1, 1), 100)
        t = datetime.now(timezone.utc)
        jobs = self.tables["calendar_jobs"]
        for j in jobs:
            if j["status"] == "running" and _dt(j["claimed_at"]) < t - timedelta(minutes=15):
                a = self.by_id("appointments", j["appointment_id"])
                if j["appointment_version"] != a["version"] or any(y["appointment_id"] == j["appointment_id"] and y["status"] == "pending" for y in jobs):
                    j.update(status="superseded", finished_at=now(), error_code="stale")
                elif j["attempts"] >= 5:
                    j.update(status="failed", finished_at=now(), error_code="lost")
                else:
                    j.update(status="pending", claimed_at=None, next_attempt_at=now(), error_code="lost")
        out = []
        for j in sorted((j for j in jobs if j["status"] == "pending" and _dt(j["next_attempt_at"]) <= t), key=lambda j: (j["next_attempt_at"], j["id"]))[:200]:
            if any(y["appointment_id"] == j["appointment_id"] and y["status"] == "running" for y in jobs):
                continue
            a = self.by_id("appointments", j["appointment_id"])
            wo = self.by_id("work_orders", a["work_order_id"])
            cu = self.by_id("customers", wo["customer_id"])
            cc = self.cal_conn(j["owner_id"])
            prefs = next((p for p in self.tables["appointment_reminder_prefs"] if p["appointment_id"] == a["id"]), None)
            code = ("stale" if j["appointment_version"] != a["version"] else "no_connection" if cc is None else "reconnect" if cc["status"] != "active"
                    else "no_calendar" if not cc["calendar_id"] else None)
            if code:
                j.update(status="superseded" if code == "stale" else "skipped", error_code=code, finished_at=now())
                continue
            j.update(status="running", attempts=j["attempts"] + 1, claimed_at=now())
            out.append({"id": j["id"], "action": j["action"], "attempts": j["attempts"], "owner_id": j["owner_id"], "appointment_id": a["id"],
                        "appointment_version": j["appointment_version"], "appointment_kind": a["kind"], "appointment_status": a["status"],
                        "starts_at": a["starts_at"], "duration_minutes": a["duration_minutes"], "location": a["location"],
                        "customer_name": cu["full_name"], "customer_phone": cu["phone"],
                        "day_before": prefs["day_before"] if prefs else True, "hours_before": prefs["hours_before"] if prefs else 3,
                        "calendar_id": cc["calendar_id"], "token_encrypted": cc["token_encrypted"]})
            if len(out) >= limit:
                break
        return out

    def rpc_finish_calendar_job(self, b):
        if b["p_result"] not in ("done", "retry", "failed", "skipped"):
            raise Err(400, "22023")
        if b["p_code"] is not None and not re.fullmatch("[a-z0-9_]{1,40}", b["p_code"]):
            raise Err(400, "23514")
        jobs = self.tables["calendar_jobs"]
        j = self.by_id("calendar_jobs", b["p_id"])
        if not j or j["status"] != "running":
            return False
        a = self.by_id("appointments", j["appointment_id"])
        old = a["version"] != j["appointment_version"] or any(y["appointment_id"] == j["appointment_id"] and y["status"] == "pending" for y in jobs)
        if b["p_result"] == "retry" and old:
            j.update(status="superseded", finished_at=now(), error_code="stale")
        elif b["p_result"] == "retry" and j["attempts"] < 5:
            j.update(status="pending", claimed_at=None, error_code=b["p_code"],
                     next_attempt_at=_iso(datetime.now(timezone.utc) + timedelta(minutes=2 ** j["attempts"])))
        else:
            j.update(status={"done": "done", "skipped": "skipped", "defer": "skipped"}.get(b["p_result"], "failed"), finished_at=now(),
                     error_code=None if b["p_result"] == "done" else b["p_code"])
        return True


def _search_customers(self, sub, q):
    """Mirror of public.search_customers (SECURITY INVOKER: only the caller's rows). The pattern is a literal, case-insensitive
    substring, as the escaped ILIKE is; a phone-like query also matches the digits of the stored phone."""
    q = q.strip()
    if not 2 <= len(q) <= 60:
        return []
    digits = "".join(ch for ch in q if ch.isdigit()) if re.fullmatch(r"[0-9+()./\s-]+", q) else ""
    lit = q.casefold()
    hits = []
    for c in self.tables["customers"]:
        if c["owner_id"] != sub:
            continue
        if not (any(lit in c[k].casefold() for k in ("full_name", "phone", "address"))
                or (digits and digits in "".join(ch for ch in c["phone"] if ch.isdigit()))):
            continue
        wos = [w for w in self.tables["work_orders"] if w["customer_id"] == c["id"] and w["owner_id"] == sub]
        act = max((w for w in wos if w["status"] not in ("completed", "closed")), key=lambda w: (w["created_at"], w["id"]), default=None)
        last = max([c["updated_at"]] + [w["updated_at"] for w in wos])
        hits.append((act is None, last, c, act))
    hits.sort(key=lambda h: h[2]["id"])  # the SQL's last tiebreak (c.id), so ties never depend on insertion order
    hits.sort(key=lambda h: h[1], reverse=True)  # most recent activity first, then (stable) active ones first
    hits.sort(key=lambda h: h[0])
    return [{"id": c["id"], "full_name": c["full_name"], "phone": c["phone"], "address": c["address"],
             "wo_id": a and a["id"], "wo_title": a and a["title"], "wo_status": a and a["status"]} for _, _, c, a in hits[:10]]


FakeSupabase.search_customers = _search_customers
