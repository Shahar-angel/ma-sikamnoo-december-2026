"""Google Calendar over an injected httpx client. Least privilege: the one scope `calendar.app.created`, i.e. only a secondary
calendar this app creates. Nothing is read back except the answers to our own writes. Fixed hosts, timeouts, no redirects, a size
cap, and no token, code or body is ever logged: errors carry a short code only. The event id is derived from the appointment, so
every write can be repeated safely."""
import base64
import hashlib
import json
import re
import secrets
from datetime import datetime, timedelta, timezone
from urllib.parse import quote, urlencode, urlparse

import httpx
from cryptography.fernet import Fernet, InvalidToken, MultiFernet

from app.services.reminders import _PHONE, clean

SCOPE = "https://www.googleapis.com/auth/calendar.app.created"
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"  # only ever built, never requested by us
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
API = "https://www.googleapis.com/calendar/v3"
HOSTS = {"oauth2.googleapis.com", "www.googleapis.com"}
CALENDAR_NAME = "מה סיכמנו"
TZ = "Asia/Jerusalem"
MAX_BYTES = 256 * 1024
TIMEOUT = httpx.Timeout(10.0, connect=5.0)
RETRY = {"timeout", "network", "server", "rate_limited"}
_KIND = {"diagnosis": "ביקור אבחון", "work": "ביקור לעבודה"}


class GoogleError(Exception):
    """`code` is the whole message: a short lowercase word, safe to store and log."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code

    @property
    def retry(self) -> bool:
        return self.code in RETRY


class Vault:
    """Fernet encryption of what we keep. Several keys, comma separated: the first encrypts, all decrypt (rotation).
    The owner id is part of the plaintext, so a ciphertext moved to another owner's row does not open."""

    def __init__(self, keys: str):
        parts = [k.strip() for k in keys.split(",") if k.strip()]
        if not parts:
            raise ValueError("no key")
        try:
            self._f = MultiFernet([Fernet(k) for k in parts])
        except (ValueError, TypeError):
            raise ValueError("bad key") from None

    def seal(self, owner, secret: str) -> str:
        return self._f.encrypt(f"{owner}|{secret}".encode()).decode()

    def unseal(self, owner, blob: str) -> str:
        try:
            head, _, secret = self._f.decrypt(str(blob).encode()).decode().partition("|")
        except (InvalidToken, ValueError):
            raise GoogleError("bad_token") from None
        if head != str(owner) or not secret:
            raise GoogleError("bad_token")
        return secret


def new_pkce() -> tuple[str, str]:
    """(verifier, S256 challenge)."""
    verifier = secrets.token_urlsafe(48)
    return verifier, base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()


def new_state() -> str:
    return secrets.token_urlsafe(32)


def state_hash(state: str) -> str:
    return hashlib.sha256(state.encode()).hexdigest()


def event_id(appointment_id) -> str:
    """'ma' + the uuid's hex: only 0-9a-v are allowed by Google, and the id never changes for an appointment."""
    return "ma" + str(appointment_id).replace("-", "").lower()


def event_body(row: dict) -> dict:
    """Kind and customer name, the customer's phone (when it looks like one), place, time and reminders. No amounts, link, note or token."""
    start = datetime.fromisoformat(str(row["starts_at"]).replace("Z", "+00:00")).astimezone(timezone.utc)
    end = start + timedelta(minutes=int(row["duration_minutes"]))
    fmt = lambda d: d.strftime("%Y-%m-%dT%H:%M:%SZ")
    who = clean(row.get("customer_name"))
    phone = str(row.get("customer_phone") or "").strip()
    overrides = []
    if row.get("day_before"):
        overrides.append({"method": "popup", "minutes": 1440})
    if row.get("hours_before"):
        overrides.append({"method": "popup", "minutes": int(row["hours_before"]) * 60})
    body = {
        "summary": clean(_KIND.get(row["appointment_kind"], "פגישה") + (f" - {who}" if who else ""), 100),
        "description": f"טלפון הלקוח: {phone}" if _PHONE.fullmatch(phone) else "",
        "start": {"dateTime": fmt(start), "timeZone": TZ}, "end": {"dateTime": fmt(end), "timeZone": TZ},
        "status": "confirmed" if row["appointment_status"] == "confirmed" else "tentative",
        "reminders": {"useDefault": False, "overrides": overrides},
        "visibility": "private", "guestsCanModify": False, "guestsCanInviteOthers": False, "guestsCanSeeOtherGuests": False,
    }
    if clean(row.get("location"), 200):
        body["location"] = clean(row.get("location"), 200)
    return body


class Google:
    def __init__(self, http: httpx.AsyncClient, client_id: str, client_secret: str, redirect_uri: str):
        self.http, self.cid, self.secret, self.redirect = http, client_id, client_secret, redirect_uri

    def auth_url(self, state: str, challenge: str) -> str:
        return AUTH_URL + "?" + urlencode({
            "client_id": self.cid, "redirect_uri": self.redirect, "response_type": "code", "scope": SCOPE, "access_type": "offline",
            "prompt": "consent", "include_granted_scopes": "false", "state": state, "code_challenge": challenge, "code_challenge_method": "S256"})

    async def _call(self, method: str, url: str, *, data=None, body=None, token: str | None = None) -> tuple[int, dict]:
        """(status, json). Raises GoogleError for what is worth repeating (timeout, network, 5xx, 429, rate-limit 403) or unreadable."""
        if urlparse(url).hostname not in HOSTS:
            raise GoogleError("bad_host")
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        try:
            async with self.http.stream(method, url, data=data, json=body, headers=headers, timeout=TIMEOUT, follow_redirects=False) as r:
                raw = b""
                async for chunk in r.aiter_bytes():
                    raw += chunk
                    if len(raw) > MAX_BYTES:
                        raise GoogleError("too_large")
                status = r.status_code
        except httpx.TimeoutException:
            raise GoogleError("timeout") from None
        except httpx.HTTPError:
            raise GoogleError("network") from None
        try:
            out = json.loads(raw) if raw else {}
        except ValueError:
            out = {}
        if not isinstance(out, dict):
            out = {}
        if status >= 500:
            raise GoogleError("server")
        if status == 429 or (status == 403 and _rate(out)):
            raise GoogleError("rate_limited")
        if 300 <= status < 400:
            raise GoogleError("rejected")
        return status, out

    async def _token(self, data: dict) -> dict:
        status, out = await self._call("POST", TOKEN_URL, data={"client_id": self.cid, "client_secret": self.secret, **data})
        if status != 200:
            raise GoogleError("invalid_grant" if out.get("error") == "invalid_grant" else "rejected")
        if not isinstance(out.get("access_token"), str) or not out["access_token"]:
            raise GoogleError("bad_response")
        return out

    async def exchange_code(self, code: str, verifier: str) -> tuple[str, str]:
        """(refresh_token, access_token). The granted scope must be exactly ours and a refresh token must be there; otherwise whatever
        was granted is revoked and the error says why."""
        out = await self._token({"grant_type": "authorization_code", "code": code, "redirect_uri": self.redirect, "code_verifier": verifier})
        refresh = out.get("refresh_token") if isinstance(out.get("refresh_token"), str) else ""
        scopes = set(str(out.get("scope", "")).split())
        if scopes != {SCOPE} or not refresh:
            await self.revoke(refresh or out["access_token"])
            raise GoogleError("scope_missing" if scopes != {SCOPE} else "no_refresh_token")
        return refresh, out["access_token"]

    async def refresh(self, refresh_token: str) -> tuple[str, str | None]:
        """(access_token, a rotated refresh token or None)."""
        out = await self._token({"grant_type": "refresh_token", "refresh_token": refresh_token})
        new = out.get("refresh_token")
        return out["access_token"], new if isinstance(new, str) and new and new != refresh_token else None

    async def revoke(self, token: str) -> bool:
        try:
            status, _ = await self._call("POST", REVOKE_URL, data={"token": token})
        except GoogleError:
            return False
        return status == 200

    async def create_calendar(self, access: str) -> str:
        status, out = await self._call("POST", f"{API}/calendars", body={"summary": CALENDAR_NAME, "timeZone": TZ}, token=access)
        if status == 401:
            raise GoogleError("unauthorized")
        if status != 200 or not isinstance(out.get("id"), str) or not out["id"]:
            raise GoogleError("rejected")
        return out["id"]

    def _events(self, calendar_id: str) -> str:
        return f"{API}/calendars/{quote(calendar_id, safe='')}/events"

    async def upsert_event(self, access: str, calendar_id: str, eid: str, body: dict) -> None:
        """PUT; 404 -> insert with our id; 409 (the id exists, e.g. a deleted event) -> PUT again, which brings it back."""
        url, q = f"{self._events(calendar_id)}/{eid}", "?sendUpdates=none"
        for step in ("put", "post", "put"):
            if step == "put":
                status, _ = await self._call("PUT", url + q, body=body, token=access)
            else:
                status, _ = await self._call("POST", self._events(calendar_id) + q, body={**body, "id": eid}, token=access)
            if status == 200:
                return
            if status == 401:
                raise GoogleError("unauthorized")
            if step == "put" and status == 404:
                continue  # not there: insert
            if step == "post" and status == 404:
                raise GoogleError("calendar_missing")  # the calendar itself is gone
            if step == "post" and status == 409:
                continue
            raise GoogleError("rejected")
        raise GoogleError("rejected")

    async def delete_event(self, access: str, calendar_id: str, eid: str) -> None:
        status, _ = await self._call("DELETE", f"{self._events(calendar_id)}/{eid}?sendUpdates=none", token=access)
        if status == 401:
            raise GoogleError("unauthorized")
        if status not in (200, 204, 404, 410):  # gone already is what we wanted
            raise GoogleError("rejected")


def _rate(out: dict) -> bool:
    err = out.get("error")
    reasons = {str(e.get("reason")) for e in err.get("errors", []) if isinstance(e, dict)} if isinstance(err, dict) and isinstance(err.get("errors"), list) else set()
    return bool(reasons & {"rateLimitExceeded", "userRateLimitExceeded", "quotaExceeded", "dailyLimitExceeded"})
