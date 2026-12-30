"""Thin PostgREST client. The user client carries the publishable key plus the request's own JWT, so RLS applies."""
import hashlib
import hmac
import logging
from datetime import datetime, timezone
from decimal import Decimal
from enum import Enum
from uuid import UUID

import httpx

from app.core.errors import UNAVAILABLE, AppError

log = logging.getLogger("app")


IS_NULL = "is.null"
NOT_NULL = "not.is.null"
PAGE = 1000  # PostgREST's max_rows: a bigger page is silently cut
MAX_ALL = 10_000  # select_all gives up beyond this instead of returning partial totals
BUCKET = "work-files"


def eq(value: UUID | Enum | int) -> str:
    """The only way to put a value into a filter: UUIDs, enums and ints are safe by construction."""
    if isinstance(value, UUID):
        return f"eq.{value}"
    if isinstance(value, Enum):
        return f"eq.{value.value}"
    if isinstance(value, int) and not isinstance(value, bool):
        return f"eq.{value}"
    raise TypeError("filter values must be UUID, Enum or int")


def _utc(value: datetime) -> str:
    if value.tzinfo is None:
        raise TypeError("filter datetimes must be timezone-aware")
    return value.astimezone(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")  # zero-padded year on every OS (strftime("%Y") is not on glibc); safe by construction: no comma, plus or space


def gte(value: datetime) -> str:
    return f"gte.{_utc(value)}"


def lt(value: datetime) -> str:
    return f"lt.{_utc(value)}"


def any_ids(values) -> str:
    """`in.(a,b)` filter from UUIDs only (safe by construction, like eq)."""
    if not values or not all(isinstance(v, UUID) for v in values):
        raise TypeError("filter values must be non-empty UUIDs")
    return "in.(" + ",".join(sorted(str(v) for v in values)) + ")"


def any_of(values) -> str:
    """`in.(a,b)` filter from enum members only (safe by construction, like eq)."""
    if not values or not all(isinstance(v, Enum) for v in values):
        raise TypeError("filter values must be non-empty Enums")
    return "in.(" + ",".join(sorted(v.value for v in values)) + ")"


def _fail(status: int, code: str) -> AppError:
    if status == 401:
        return AppError(401, "unauthorized", "נדרשת התחברות מחדש", {"WWW-Authenticate": "Bearer"})
    if status == 403 or code == "42501":
        return AppError(403, "forbidden", "אין הרשאה לפעולה זו")
    if code == "23505":
        return AppError(409, "conflict", "הרשומה כבר קיימת")
    if code == "23503":
        return AppError(422, "invalid_reference", "הפנייה לרשומה שאינה קיימת או שאינה זמינה")
    if code in ("23514", "22003"):  # check violation; numeric overflow (a total past numeric(12,2))
        return AppError(422, "validation_error", "הנתונים שנשלחו אינם תקינים")
    if code == "P0001" or status == 409:
        return AppError(409, "conflict", "הפעולה מתנגשת עם מצב הרשומה")
    if status == 404:
        return AppError(404, "not_found", "הפריט לא נמצא")
    return AppError(502, "upstream_error", "שירות הנתונים אינו זמין כרגע")


class Supabase:
    def __init__(self, http: httpx.AsyncClient, base_url: str, apikey: str, jwt: str | None = None):
        self.http, self.base = http, base_url
        self.headers = {"apikey": apikey}
        if jwt:  # secret keys are not JWTs and go in apikey only
            self.headers["Authorization"] = f"Bearer {jwt}"

    async def _send(self, method: str, url: str, what: str, *, params=None, body=None, content=None, headers=None):
        h = {**self.headers, **(headers or {})}
        if method != "GET" and "/rest/v1/" in url:
            h["Prefer"] = "return=representation"
        try:
            r = await self.http.request(method, url, params=params, json=body, content=content, headers=h)
        except httpx.TimeoutException:
            log.warning("supabase %s %s timeout", method, what)
            raise AppError(504, "upstream_timeout", "שירות הנתונים לא הגיב בזמן")
        except httpx.HTTPError:
            log.warning("supabase %s %s unreachable", method, what)
            raise AppError(502, "upstream_error", "שירות הנתונים אינו זמין כרגע")
        if r.status_code >= 400:
            try:
                code = str(r.json().get("code", ""))[:20]
            except (ValueError, AttributeError):
                code = ""
            log.warning("supabase %s %s -> %s %s", method, what, r.status_code, code)
            raise _fail(r.status_code, code)
        try:
            return r.json(parse_float=Decimal)  # amounts stay exact
        except ValueError:
            raise AppError(502, "upstream_error", "שירות הנתונים אינו זמין כרגע")

    async def call(self, method: str, table: str, *, params: dict | None = None, body: dict | None = None) -> list[dict]:
        rows = await self._send(method, f"{self.base}/rest/v1/{table}", table, params=params, body=body)
        if not isinstance(rows, list):
            raise AppError(502, "upstream_error", "שירות הנתונים אינו זמין כרגע")
        return rows

    async def rpc(self, fn: str, args: dict) -> bool:
        out = await self._send("POST", f"{self.base}/rest/v1/rpc/{fn}", "rpc " + fn, body=args)
        if not isinstance(out, bool):
            raise AppError(502, "upstream_error", "שירות הנתונים אינו זמין כרגע")
        return out

    async def rpc_rows(self, fn: str, args: dict) -> list[dict]:
        out = await self._send("POST", f"{self.base}/rest/v1/rpc/{fn}", "rpc " + fn, body=args)
        if not isinstance(out, list):
            raise AppError(502, "upstream_error", "שירות הנתונים אינו זמין כרגע")
        return out

    async def upload(self, path: str, content_type: str, size: int, chunks) -> None:
        """Insert-only upload (x-upsert false); the path is built by the caller from ids and a uuid, never a file name."""
        await self._send("POST", f"{self.base}/storage/v1/object/{BUCKET}/{path}", "storage upload", content=chunks,
                         headers={"Content-Type": content_type, "Content-Length": str(size), "x-upsert": "false"})

    async def remove(self, path: str) -> None:
        """Delete one stored object (service key only: the bucket has no delete policy for users). Already gone (404) is fine."""
        try:
            await self._send("DELETE", f"{self.base}/storage/v1/object/{BUCKET}/{path}", "storage delete")
        except AppError as e:
            if e.status != 404:
                raise

    async def sign(self, path: str, seconds: int) -> str:
        out = await self._send("POST", f"{self.base}/storage/v1/object/sign/{BUCKET}/{path}", "storage sign", body={"expiresIn": seconds})
        url = out.get("signedURL") if isinstance(out, dict) else None
        if not isinstance(url, str) or not url.startswith("/object/sign/"):
            raise AppError(502, "upstream_error", "שירות הנתונים אינו זמין כרגע")
        return f"{self.base}/storage/v1{url}"

    async def select(self, table, params=None):
        return await self.call("GET", table, params=params)

    async def select_all(self, table, params):
        """Every matching row, paged until an empty page. `params` must carry a deterministic `order` (ending in id).
        Over MAX_ALL rows it fails closed (503): a partial list would give wrong totals."""
        if "order" not in params:
            raise ValueError("select_all needs an order")
        out: list[dict] = []
        while rows := await self.select(table, {**params, "limit": str(PAGE), "offset": str(len(out))}):
            out += rows
            if len(out) > MAX_ALL:
                log.error("select_all over the cap: %s", table)
                raise AppError(503, "too_many_rows", "יש יותר מדי רשומות לעיבוד מלא. פנו לתמיכה")
        return out

    async def insert(self, table, row):
        return (await self.call("POST", table, body=row))[0]

    async def update(self, table, filters, patch):
        """Returns the updated rows; empty means no visible row matched the filters."""
        return await self.call("PATCH", table, params=filters, body=patch)


class SupabaseFactory:
    def __init__(self, http: httpx.AsyncClient, settings):
        self.http, self.s = http, settings

    def for_user(self, jwt: str) -> Supabase:
        return Supabase(self.http, self.s.supabase_url, self.s.publishable_key, jwt)

    def mac(self, data: bytes) -> bytes:
        """HMAC-SHA256 under the server's secret key (the removal links of the messages)."""
        if not self.s.secret_key:
            raise RuntimeError("SUPABASE_SECRET_KEY is required for MESSAGING=live")
        return hmac.new(self.s.secret_key.encode(), data, hashlib.sha256).digest()

    def service(self) -> Supabase:
        """Only services/portal, permissions, audit, reminders and calendar_sync may call this. Never falls back to the publishable key."""
        if not self.s.secret_key:
            raise UNAVAILABLE
        return Supabase(self.http, self.s.supabase_url, self.s.secret_key)
