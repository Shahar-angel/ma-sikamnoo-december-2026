"""In-memory Supabase: JWKS, and PostgREST with eq filters, RLS by JWT sub, column grants and the key constraints."""
import json
import uuid
from datetime import datetime, timezone

import httpx
import jwt

PUB = "pub-key-for-tests"
URL = "https://proj.supabase.test"
INSERT_COLS = {
    "profiles": {"id", "full_name", "phone", "business_name"},
    "customers": {"owner_id", "full_name", "phone", "email", "address"},
    "work_orders": {"owner_id", "customer_id", "title", "description", "address", "status"},
}
UPDATE_COLS = {
    "profiles": {"full_name", "phone", "business_name"},
    "customers": {"full_name", "phone", "email", "address"},
    "work_orders": {"title", "description", "address", "status"},
}
NOT_NULL = {"profiles": {"full_name"}, "customers": {"full_name", "phone", "address"}, "work_orders": {"customer_id", "title"}}


def now():
    return datetime.now(timezone.utc).isoformat()


class FakeSupabase:
    def __init__(self, public_key, kid):
        self.public_key, self.kid = public_key, kid
        self.tables = {"profiles": [], "customers": [], "work_orders": []}
        self.log = []  # (method, table, params, body, headers)
        self.jwks_calls = 0
        self.jwks_keys = None  # set by the test
        self.fail = None  # "timeout" | "down" | status int | "garbage"
        self.before_patch = None  # callback(table, params) to simulate a concurrent writer

    def transport(self):
        return httpx.MockTransport(self.handle)

    def err(self, status, code):
        return httpx.Response(status, json={"code": code, "message": "secret-detail", "details": "internal"})

    def handle(self, req: httpx.Request):
        if req.url.path == "/auth/v1/.well-known/jwks.json":
            self.jwks_calls += 1
            if self.fail == "jwks":
                return httpx.Response(500)
            return httpx.Response(200, json={"keys": self.jwks_keys})
        table = req.url.path.removeprefix("/rest/v1/")
        params = dict(req.url.params.multi_items())
        body = json.loads(req.content) if req.content else None
        self.log.append((req.method, table, params, body, dict(req.headers)))
        if self.fail == "timeout":
            raise httpx.ReadTimeout("t", request=req)
        if self.fail == "down":
            raise httpx.ConnectError("c", request=req)
        if isinstance(self.fail, tuple):
            return self.err(*self.fail)
        if isinstance(self.fail, int):
            return self.err(self.fail, "XX000")
        if self.fail == "garbage":
            return httpx.Response(200, text="<html>")
        if req.headers.get("apikey") != PUB:
            return self.err(401, "PGRST301")
        try:
            sub = jwt.decode(req.headers.get("authorization", "")[7:], self.public_key, algorithms=["ES256"], audience="authenticated")["sub"]
        except jwt.PyJWTError:
            return self.err(401, "PGRST301")
        rows = self.tables[table]
        owner_col = "id" if table == "profiles" else "owner_id"
        visible = [r for r in rows if r[owner_col] == sub]  # RLS
        if req.method == "GET":
            return httpx.Response(200, json=self.page(self.filter(visible, params), params))
        if req.method == "POST":
            return self.post(table, sub, body)
        if req.method == "PATCH":
            if self.before_patch:
                self.before_patch(table, params)
            return self.patch(table, self.filter(visible, params), body)
        return httpx.Response(405)

    def filter(self, rows, params):
        for k, v in params.items():
            if k in ("order", "limit", "offset", "select"):
                continue
            assert v.startswith("eq.") and "," not in k, f"unexpected filter {k}={v}"
            rows = [r for r in rows if str(r.get(k)) == v[3:]]
        return rows

    def page(self, rows, params):
        for key in reversed(params.get("order", "").split(",")) if "order" in params else []:
            col, _, d = key.partition(".")
            rows = sorted(rows, key=lambda r: r[col], reverse=d == "desc")
        off, lim = int(params.get("offset", 0)), int(params.get("limit", 1000))
        return rows[off:off + lim]

    def post(self, table, sub, body):
        if set(body) - INSERT_COLS[table]:
            return self.err(400, "PGRST204")
        if any(body.get(c) is None for c in NOT_NULL[table]):
            return self.err(400, "23502")
        if body.get("owner_id", body.get("id")) != sub:
            return self.err(403, "42501")  # RLS with check
        row = {"id": str(uuid.uuid4()), "created_at": now(), "updated_at": now(), **body}
        if table == "profiles":
            row["id"] = body["id"]
            if any(r["id"] == row["id"] for r in self.tables[table]):
                return self.err(409, "23505")
            row = {"phone": None, "business_name": None, **row}
        if table == "customers":
            if not any(p["id"] == sub for p in self.tables["profiles"]):
                return self.err(409, "23503")
            row = {"email": None, **row}
        if table == "work_orders":
            if not any(c["id"] == body["customer_id"] and c["owner_id"] == sub for c in self.tables["customers"]):
                return self.err(409, "23503")  # composite FK
            row = {"description": None, "address": None, "status": "draft", "opened_at": None, "completed_at": None, **row}
            if row["status"] != "draft":
                row["opened_at"] = now()
        self.tables[table].append(row)
        return httpx.Response(201, json=[row])

    def patch(self, table, matched, body):
        if set(body) - UPDATE_COLS[table]:
            return self.err(400, "PGRST204")
        for r in matched:
            r.update(body, updated_at=now())
            if table == "work_orders" and r["status"] != "draft" and not r["opened_at"]:
                r["opened_at"] = now()
        return httpx.Response(200, json=matched)
