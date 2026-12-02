"""A Google stand-in for tests: OAuth token endpoint (PKCE, client secret, redirect), revoke, calendar creation and events (PUT, POST,
DELETE with the tombstones Google keeps). Only httpx.MockTransport: nothing leaves the process. `calls` records (method, host, path,
query, json body or form) for assertions; tokens are never put in it."""
import base64
import hashlib
import json
import secrets
from urllib.parse import parse_qs, unquote

import httpx

from app.services.google_calendar import SCOPE

CLIENT_ID, CLIENT_SECRET, REDIRECT = "client-id-test", "client-secret-DO_NOT_LOG", "https://app.example.test/calendar/callback"
HOSTS = {"oauth2.googleapis.com", "www.googleapis.com"}


class FakeGoogle:
    def __init__(self):
        self.calls = []
        self.codes = {}  # code -> dict(challenge, scope, refresh_token or None)
        self.refresh_tokens = {}  # refresh token -> still valid
        self.access = set()
        self.calendars = {}  # id -> {event id -> event}
        self.revoked = []
        self.rotate = False  # token refresh returns a new refresh token
        self.script = []  # [(predicate(method, path), response or exception)], consumed in order
        self.auth_query = None

    def transport(self):
        return httpx.MockTransport(self.handle)

    # ---- test helpers ----
    def grant(self, auth_url: str, scope: str = SCOPE, refresh: bool = True) -> str:
        """The user approved the consent screen opened with this URL: returns the authorization code."""
        q = {k: v[0] for k, v in parse_qs(auth_url.split("?", 1)[1]).items()}
        self.auth_query = q
        code = "4/" + secrets.token_urlsafe(24)
        self.codes[code] = {"challenge": q["code_challenge"], "scope": scope, "refresh": ("rt-" + secrets.token_hex(8)) if refresh else None}
        return code

    def expire_access(self):
        self.access.clear()

    def revoke_grant(self):
        self.refresh_tokens = {k: False for k in self.refresh_tokens}

    def events(self, cal=None):
        cal = cal or next(iter(self.calendars))
        return self.calendars[cal]

    def live(self, cal=None):
        return {k: v for k, v in self.events(cal).items() if v["status"] != "cancelled"}

    def on(self, predicate, response):
        self.script.append((predicate, response))

    # ---- the wire ----
    def reply(self, status, data=None):
        return httpx.Response(status, json=data if data is not None else {})

    def handle(self, req: httpx.Request):
        host, path = req.url.host, unquote(req.url.path)
        ctype = req.headers.get("content-type", "")
        body = None
        if req.content:
            body = {k: v[0] for k, v in parse_qs(req.content.decode()).items()} if "urlencoded" in ctype else json.loads(req.content)
        self.calls.append((req.method, host, path, dict(req.url.params), body))
        assert host in HOSTS and req.url.scheme == "https", f"unexpected destination {host}"
        for i, (pred, resp) in enumerate(self.script):
            if pred(req.method, path):
                self.script.pop(i)
                if isinstance(resp, Exception):
                    raise resp
                return resp
        if path == "/token":
            return self.token(body)
        if path == "/revoke":
            self.revoked.append(body["token"])
            if body["token"] in self.refresh_tokens:
                self.refresh_tokens[body["token"]] = False  # a revoked refresh token is dead
            return self.reply(200)
        token = req.headers.get("authorization", "")[7:]
        if token not in self.access:
            return self.reply(401, {"error": {"code": 401, "message": "Invalid Credentials"}})
        if path == "/calendar/v3/calendars" and req.method == "POST":
            assert body["summary"] == "מה סיכמנו"
            cid = secrets.token_hex(6) + "@group.calendar.google.com"
            self.calendars[cid] = {}
            return self.reply(200, {"id": cid, "summary": body["summary"]})
        parts = path.split("/")  # '', calendar, v3, calendars, <id>, events[, <eid>]
        cid = parts[4]
        if cid not in self.calendars:
            return self.reply(404, {"error": {"code": 404, "message": "Not Found"}})
        store = self.calendars[cid]
        if req.method == "POST" and len(parts) == 6:
            if body["id"] in store:
                return self.reply(409, {"error": {"code": 409, "message": "The requested identifier already exists."}})
            store[body["id"]] = {**body, "status": body.get("status", "confirmed")}
            return self.reply(200, store[body["id"]])
        eid = parts[6]
        if req.method == "PUT":
            if eid not in store:
                return self.reply(404)
            store[eid] = {**body, "id": eid, "status": body.get("status", "confirmed")}  # a PUT brings a deleted event back
            return self.reply(200, store[eid])
        if req.method == "DELETE":
            if eid not in store or store[eid]["status"] == "cancelled":
                return self.reply(410 if eid in store else 404)
            store[eid]["status"] = "cancelled"  # the tombstone stays: the id cannot be inserted again
            return httpx.Response(204)
        return self.reply(405)

    def token(self, form):
        if form.get("client_id") != CLIENT_ID or form.get("client_secret") != CLIENT_SECRET:
            return self.reply(401, {"error": "invalid_client"})
        if form["grant_type"] == "authorization_code":
            c = self.codes.pop(form.get("code"), None)
            verifier = form.get("code_verifier", "")
            challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
            if c is None or c["challenge"] != challenge or form.get("redirect_uri") != REDIRECT:
                return self.reply(400, {"error": "invalid_grant"})
            acc = "at-" + secrets.token_hex(8)
            self.access.add(acc)
            if c["refresh"]:
                self.refresh_tokens[c["refresh"]] = True
            return self.reply(200, {"access_token": acc, "expires_in": 3599, "token_type": "Bearer", "scope": c["scope"],
                                    **({"refresh_token": c["refresh"]} if c["refresh"] else {})})
        if form["grant_type"] == "refresh_token":
            old = form.get("refresh_token")
            if not self.refresh_tokens.get(old):
                return self.reply(400, {"error": "invalid_grant", "error_description": "Token has been expired or revoked."})
            acc = "at-" + secrets.token_hex(8)
            self.access.add(acc)
            out = {"access_token": acc, "expires_in": 3599, "token_type": "Bearer", "scope": SCOPE}
            if self.rotate:
                new = "rt-" + secrets.token_hex(8)
                self.refresh_tokens[new] = True
                out["refresh_token"] = new
            return self.reply(200, out)
        return self.reply(400, {"error": "unsupported_grant_type"})
