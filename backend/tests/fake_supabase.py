"""In-memory Supabase: JWKS, PostgREST (eq / is.null filters, RLS by JWT sub, column grants, service role),
the relevant constraints and triggers of the migrations, the pre-approval RPC and private storage."""
import json
import re
import uuid
from datetime import datetime, timezone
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
       "approvals", "attachments", "audit_log", "portal_tokens", "ai_tasks", "notifications", "customer_updates", "app_settings"}
GRANTS = {t: {"select", "insert", "update"} for t in ALL - {"work_events", "approvals", "audit_log", "portal_tokens", "customer_updates", "app_settings"}}
GRANTS |= {"work_events": {"select", "insert"}, "approvals": {"select"}, "audit_log": {"select"},
           "customer_updates": {"select"}, "app_settings": {"select"}}  # portal_tokens: none; customer_updates/app_settings: the backend (service) writes
INSERT_COLS = {
    "profiles": {"id", "full_name", "phone", "business_name"},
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
    "ai_tasks": {"owner_id", "work_order_id", "task_type", "input_reference", "result", "confidence", "status"},
    "notifications": {"owner_id", "work_order_id", "notification_type", "destination", "status", "sent_at"},
}
UPDATE_COLS = {
    "profiles": {"full_name", "phone", "business_name"},
    "customers": {"full_name", "phone", "email", "address"},
    "work_orders": {"title", "description", "address", "status"},
    "work_agreements": {"total_amount", "currency", "terms", "status", "items", "net_amount", "add_vat", "is_estimate", "overrun_cap"},
    "permissions": {"maximum_amount", "permitted_scope", "conditions", "valid_until", "status"},
    "change_requests": {"description", "additional_amount", "additional_time", "status", "items", "net_amount", "add_vat"},
    "attachments": {"transcription_text"},
    "ai_tasks": {"work_order_id", "result", "confidence", "status"},
    "notifications": {"status", "sent_at"},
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
               "approval", "file", "work_progress", "completion_summary", "correction", "system"}
SOURCES = {"original", "ai_extracted", "ai_inference", "professional_confirmed", "customer_approved"}
TARGET = {"agreement": ("work_agreements", "agreement_id"), "change_request": ("change_requests", "change_request_id"),
          "permission": ("permissions", "permission_id")}


def now():
    return datetime.now(timezone.utc).isoformat()


class Err(Exception):
    def __init__(self, status, code):
        self.status, self.code = status, code


class FakeSupabase:
    def __init__(self, public_key, kid):
        self.public_key, self.kid = public_key, kid
        self.tables = {t: [] for t in ALL}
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
                return self.rpc(name[4:], role, body)
            if name not in self.tables:
                return self.err(404, "PGRST205")
            return self.rest(req.method, name, params, body, role, sub)
        except Err as e:
            return self.err(e.status, e.code)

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
    def rpc(self, fn, role, body):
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
        owner_col = "id" if table == "profiles" else "owner_id"
        visible = self.tables[table] if role == "service" or table == "app_settings" else [r for r in self.tables[table] if r[owner_col] == sub]
        if op == "select":
            return self.ok(200, self.page(self.filter(visible, params), params))
        if op == "insert":
            return self.ok(201, [self.post(table, role, sub, body)])
        if self.before_patch:
            self.before_patch(table, params)
        return self.ok(200, self.patch(table, role, self.filter(visible, params), body))

    def filter(self, rows, params):
        for k, v in params.items():
            if k in ("order", "limit", "offset", "select"):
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
        row.update({"phone": None, "business_name": None, **row})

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
                               or row["source_type"] == "customer_approved"
                               or (row.get("source_reference") or "").lower().startswith("permission ")):
            raise Err(403, "42501")
        row.update({"source_reference": None, "visibility": "customer", "created_by": None, "corrects_event_id": None, **row})
        if row["event_type"] not in EVENT_TYPES or row["source_type"] not in SOURCES or not row["description"].strip():
            raise Err(400, "23514")
        if row["visibility"] not in ("customer", "internal") or (row["visibility"] == "internal" and row["event_type"] != "system"):
            raise Err(400, "23514")
        if (row["event_type"] == "correction") != (row["corrects_event_id"] is not None):
            raise Err(400, "23514")
        self.wo_fk(row)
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
        row.update({"work_order_id": None, "input_reference": None, "result": None, "confidence": None, "status": "pending", **row})
        if row["status"] not in ("pending", "completed", "failed", "needs_clarification", "confirmed", "dismissed"):
            raise Err(400, "23514")
        if row["work_order_id"]:
            self.wo_fk(row)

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
        self.wo_fk(row)
        row.update({"revoked_at": None, "last_used_at": None, **row})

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
        self.event(row, "approval", ("הלקוח אישר: " if d == "approved" else "הלקוח דחה: ") + "x", "customer_approved",
                   f"{row['approval_type']} v{row['request_version']}")

    def patch(self, table, role, matched, body):
        if role == "user" and set(body) - UPDATE_COLS.get(table, set()):
            raise Err(400, "PGRST204")
        if role == "service" and table == "customer_updates" and set(body) - {"seen_at", "question", "question_at"}:
            raise Err(403, "42501")
        body = {k: Decimal(str(v)) if k in AMOUNTS and v is not None else v for k, v in body.items()}
        for r in matched:
            new = {**r, **body}
            if table in ("work_agreements", "change_requests"):
                self.money(new, r, table)
            if table == "customer_updates":
                self.upd_customer_updates(new, r)
            if role == "user":
                getattr(self, "upd_" + table, lambda *a: None)(new, r)
            if "updated_at" in r:
                new["updated_at"] = now()
            r.update(new)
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
