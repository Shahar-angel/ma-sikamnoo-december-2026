"""Thin PostgREST client. The user client carries the publishable key plus the request's own JWT, so RLS applies."""
import logging
from enum import Enum
from uuid import UUID

import httpx

from app.core.errors import AppError

log = logging.getLogger("app")


def eq(value: UUID | Enum) -> str:
    """The only way to put a value into a filter: UUIDs and enums are safe by construction."""
    if isinstance(value, UUID):
        return f"eq.{value}"
    if isinstance(value, Enum):
        return f"eq.{value.value}"
    raise TypeError("filter values must be UUID or Enum")


def _fail(status: int, code: str) -> AppError:
    if status == 401:
        return AppError(401, "unauthorized", "נדרשת התחברות מחדש", {"WWW-Authenticate": "Bearer"})
    if status == 403 or code == "42501":
        return AppError(403, "forbidden", "אין הרשאה לפעולה זו")
    if code == "23505":
        return AppError(409, "conflict", "הרשומה כבר קיימת")
    if code == "23503":
        return AppError(422, "invalid_reference", "הפנייה לרשומה שאינה קיימת או שאינה זמינה")
    if code == "23514":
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

    async def call(self, method: str, table: str, *, params: dict | None = None, body: dict | None = None) -> list[dict]:
        headers = dict(self.headers)
        if method != "GET":
            headers["Prefer"] = "return=representation"
        try:
            r = await self.http.request(method, f"{self.base}/rest/v1/{table}", params=params, json=body, headers=headers)
        except httpx.TimeoutException:
            log.warning("supabase %s %s timeout", method, table)
            raise AppError(504, "upstream_timeout", "שירות הנתונים לא הגיב בזמן")
        except httpx.HTTPError:
            log.warning("supabase %s %s unreachable", method, table)
            raise AppError(502, "upstream_error", "שירות הנתונים אינו זמין כרגע")
        if r.status_code >= 400:
            try:
                code = str(r.json().get("code", ""))[:20]
            except (ValueError, AttributeError):
                code = ""
            log.warning("supabase %s %s -> %s %s", method, table, r.status_code, code)
            raise _fail(r.status_code, code)
        try:
            rows = r.json()
        except ValueError:
            raise AppError(502, "upstream_error", "שירות הנתונים אינו זמין כרגע")
        if not isinstance(rows, list):
            raise AppError(502, "upstream_error", "שירות הנתונים אינו זמין כרגע")
        return rows

    async def select(self, table, params=None):
        return await self.call("GET", table, params=params)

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

    def service(self) -> Supabase:  # not used in round 1; portal and permissions services will use it
        return Supabase(self.http, self.s.supabase_url, self.s.secret_key)
