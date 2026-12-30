"""Real sending: SMS through TextMe, e-mail through Resend. MESSAGING=live only. Fixed hosts, timeouts, no redirects, a size cap,
and nothing sensitive (destination, text, token, provider answer) is ever logged or kept: only codes leave this module.
TextMe has no duplicate protection (a repeated call is sent and billed again), so an ambiguous outcome is never resent."""
import base64
import hashlib
import hmac
import html
import json
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

import httpx

from app.agents.hebrew import to_local
from app.services import messaging
from app.services.messaging import Result, failed, retry, sent, unknown

TEXTME_URL = "https://my.textme.co.il/api"
RESEND_URL = "https://api.resend.com/emails"
TIMEOUT = httpx.Timeout(10.0, connect=5.0)
MAX_BYTES = 64 * 1024
SUBJECT = "מה סיכמנו: הודעה על פגישה"
STOP = "להפסקת ההודעות"
# A plain attachment (METHOD:PUBLISH), not an invitation: an invitation needs an organizer address that receives the accept/decline
# replies, and ours is a no-reply sender.
ICS_NOTE = {False: "מצורף קובץ יומן. פתחו אותו כדי להוסיף את הפגישה ליומן או לעדכן אותה.",
            True: "מצורף קובץ יומן שמסמן שהפגישה בוטלה. אם הפגישה עדיין מופיעה ביומן שלכם, מחקו אותה."}
MAX_BASE = 90  # a longer PORTAL_BASE_URL leaves no room for the removal link inside one SMS
_TEXTME_SERVER = {6, 970, 998, 999}  # a failure on their side: the message may or may not have gone out
_DLR_FAILED = {1, 3, 4, 5, 6, 7, 14, 15, 16, 17, 18, 101, 201, 747, 998, *range(103, 133)} - {102}


class _NotSent(Exception):
    """The request surely never left."""


class LiveSender:
    simulated = False

    def __init__(self, settings, http: httpx.AsyncClient | None = None):
        s = settings
        self.http = http
        self.channels = set()
        for channel, group in (("sms", {"TEXTME_USERNAME": s.textme_username, "TEXTME_TOKEN": s.textme_token, "TEXTME_SOURCE": s.textme_source}),
                               ("email", {"RESEND_API_KEY": s.resend_api_key, "EMAIL_FROM": s.email_from})):
            if any(group.values()):
                missing = [n for n, v in group.items() if not v]
                if missing:
                    raise RuntimeError("messaging settings are incomplete, missing " + ", ".join(missing))  # names only
                self.channels.add(channel)
        if "sms" in self.channels and not re.fullmatch(r"[A-Za-z0-9]{1,11}", s.textme_source):
            raise RuntimeError("TEXTME_SOURCE must be 1-11 digits or English letters")
        if "email" in self.channels and not (messaging.normalize_email(s.email_from)
                                             or ((m := re.fullmatch(r"[^<>\r\n]{1,60}<([^<>]+)>", s.email_from)) and messaging.normalize_email(m[1]))):
            raise RuntimeError("EMAIL_FROM must be an address or Name <address>")
        self.open = s.messaging_open
        self.allowed = set()
        for raw in filter(None, (p.strip() for p in s.messaging_allowlist.split(","))):
            channel = "email" if "@" in raw else "sms"
            dest = messaging.normalize(channel, raw)
            if dest is None:
                raise RuntimeError("MESSAGING_ALLOWLIST has an entry that is not an Israeli mobile or an e-mail address")
            self.allowed.add((channel, dest))
        if not self.open and not self.allowed:
            raise RuntimeError("MESSAGING=live needs MESSAGING_ALLOWLIST, or MESSAGING_OPEN=true")
        base = urlparse(s.portal_base_url)
        if not base.hostname or len(s.portal_base_url) > MAX_BASE:
            raise RuntimeError("PORTAL_BASE_URL is required for MESSAGING=live, at most 90 characters")
        if len(s.message_hash_key) < 32:
            raise RuntimeError("MESSAGE_HASH_KEY of at least 32 characters is required for MESSAGING=live")
        self.s = s
        self.caps = {"p_per_owner": s.messaging_owner_cap, "p_global": s.messaging_global_cap}

    # ---- the gate's local half ----
    def check(self, channel: str, to: str) -> tuple[str | None, Result | None]:
        """(normalised destination, None) when it may be sent to; otherwise (None, why not)."""
        if channel not in self.channels:
            return None, messaging.skipped("channel_off")
        dest = messaging.normalize(channel, to)
        if dest is None:
            return None, failed("invalid_phone" if channel == "sms" else "invalid_email")
        if not self.open and (channel, dest) not in self.allowed:
            return None, messaging.skipped("not_allowed")
        return dest, None

    def _mac(self, label: str) -> bytes:
        return hmac.new(self.s.message_hash_key.encode(), label.encode(), hashlib.sha256).digest()

    def fingerprint(self) -> str:
        """Kept in the database at the first live run; says whether the key is still the same, and not what it is."""
        return self._mac("fingerprint").hex()

    def dest_hash(self, channel: str, dest: str) -> str:
        """What the database keeps instead of a number or an address: without the key it cannot be matched back."""
        return self._mac(f"dest:{channel}:{dest}").hex()

    def token(self, ref: str) -> str:
        """The removal token of one message: unguessable, and the same on a retry (the e-mail body stays identical under its idempotency key)."""
        return base64.urlsafe_b64encode(self._mac("unsubscribe:" + ref)[:16]).decode().rstrip("=")

    def link(self, ref: str) -> str:
        return f"{self.s.portal_base_url}/stop.html#{self.token(ref)}"

    # ---- sending ----
    async def send(self, channel: str, to: str, text: str, ref: str, link: str | None = None, ics: str | None = None) -> Result:
        """ics: a calendar file to attach (e-mail only)."""
        dest, why = self.check(channel, to)  # again: nothing leaves without passing it
        if why:
            return why
        try:
            return await (self._sms(dest, text, ref) if channel == "sms" else self._email(dest, text, ref, link, ics))
        except _NotSent:
            return retry("unreachable")

    async def _post(self, url: str, body: dict, headers: dict) -> tuple[int, object]:
        """(status, parsed JSON or None). Raises _NotSent, or httpx/ValueError when the request may have been processed."""
        try:
            async with self.http.stream("POST", url, json=body, headers=headers, timeout=TIMEOUT, follow_redirects=False) as r:
                raw = bytearray()
                async for chunk in r.aiter_bytes():
                    raw += chunk
                    if len(raw) > MAX_BYTES:
                        raise ValueError("too large")
                status = r.status_code
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout):
            raise _NotSent from None
        try:
            return status, json.loads(bytes(raw))
        except (ValueError, RecursionError):
            return status, None

    async def _textme(self, body: dict) -> tuple[int, object]:
        return await self._post(TEXTME_URL, body, {"Authorization": f"Bearer {self.s.textme_token}"})

    async def _sms(self, dest: str, text: str, ref: str) -> Result:
        phone = "0" + dest.removeprefix("+972")
        try:
            status, data = await self._textme({"sms": {"user": {"username": self.s.textme_username}, "source": self.s.textme_source,
                                                       "destinations": {"phone": [{"$": {"id": ref}, "_": phone}]}, "message": text}})
        except (httpx.HTTPError, ValueError):
            return await self._looked_up(ref, "network")
        if status == 429:
            return retry("rate_limited")
        if 400 <= status < 500 and status != 408:
            return failed(f"http_{status}")
        if status != 200:
            return await self._looked_up(ref, f"http_{status}")
        code = _int(data.get("status")) if isinstance(data, dict) else None
        if code == 0:
            return sent(_short(data.get("shipment_id")))
        if code is None:
            return await self._looked_up(ref, "bad_response")
        if code in _TEXTME_SERVER:
            return await self._looked_up(ref, f"textme_{code}")
        return failed(f"textme_{code}"[:40])

    async def _looked_up(self, ref: str, code: str) -> Result:
        """One delivery-report lookup by our external id. A record proves TextMe took it; no record proves nothing (stays unknown)."""
        now = to_local(datetime.now(timezone.utc))
        try:
            status, data = await self._textme({"dlr": {"user": {"username": self.s.textme_username}, "transactions": {"external_id": [ref]},
                                                       "from": (now - timedelta(hours=1)).strftime("%d/%m/%y %H:%M"),
                                                       "to": (now + timedelta(hours=1)).strftime("%d/%m/%y %H:%M")}})
            if status == 200 and _int(data["status"]) == 0:
                for t in data["transactions"]:
                    if t.get("external_id") == ref:
                        dlr = _int(t.get("status"))
                        return failed(f"dlr_{dlr}"[:40]) if dlr in _DLR_FAILED else sent(_short(t.get("shipment_id")))
        except (_NotSent, httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
            pass
        return unknown(code)

    async def _email(self, dest: str, text: str, ref: str, link: str | None, ics: str | None = None) -> Result:
        if ics:
            text = f"{text}\n{ICS_NOTE['STATUS:CANCELLED' in ics.splitlines()]}"
        body = {"from": self.s.email_from, "to": [dest], "subject": SUBJECT, "text": text, "html": email_html(text, link)}
        if link:
            body["text"] = f"{text}\n\n{STOP}: {link}"
            body["headers"] = {"List-Unsubscribe": f"<{link}>"}  # shortcut: no RFC 8058 one-click (the link is a page); add an endpoint if mail providers ask for it
        if ics:
            body["attachments"] = [{"filename": "appointment.ics", "content": base64.b64encode(ics.encode()).decode(),
                                    "content_type": "text/calendar; charset=utf-8; method=PUBLISH"}]
        try:
            status, data = await self._post(RESEND_URL, body, {"Authorization": f"Bearer {self.s.resend_api_key}", "Idempotency-Key": f"reminder-{ref}"})
        except (httpx.HTTPError, ValueError):
            return unknown("network")
        name = data.get("name") if isinstance(data, dict) else None
        if status == 429 or (status == 409 and name == "concurrent_idempotent_requests"):
            return retry("rate_limited" if status == 429 else "in_progress")
        if 400 <= status < 500 and status not in (408, 409):
            return failed(f"http_{status}")
        if status == 200 and isinstance(data, dict) and data.get("id"):
            return sent(_short(data["id"]))
        return unknown(f"http_{status}" if status != 200 else "bad_response")


def email_html(text: str, link: str | None) -> str:
    """The same words as the plain text, escaped. No images, no tracking."""
    lines = "".join(f"<p>{html.escape(line)}</p>" for line in text.split("\n") if line.strip())
    stop = f'<p><a href="{html.escape(link)}">{STOP}</a></p>' if link else ""
    return (f'<!doctype html><html lang="he" dir="rtl"><head><meta charset="utf-8"><title>{SUBJECT}</title></head>'
            f'<body dir="rtl" style="font-family:Arial,sans-serif;font-size:16px;line-height:1.6;color:#111;background:#fff;text-align:right">{lines}{stop}</body></html>')


def _int(v) -> int | None:
    try:
        return None if isinstance(v, (bool, float)) else int(v)
    except (TypeError, ValueError):
        return None


def _short(v) -> str | None:
    return str(v)[:200] if isinstance(v, (str, int)) and str(v) else None
