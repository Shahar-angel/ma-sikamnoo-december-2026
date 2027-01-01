"""Round 4: Google Calendar, entirely offline (fake Supabase + fake Google over httpx.MockTransport)."""
import asyncio
import json
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from cryptography.fernet import Fernet

import run_calendar
from app.core.config import Settings
from app.services.google_calendar import SCOPE, GoogleError, Vault, event_body, event_id
from tests.appointment_flow import z
from tests.conftest import A, B, hdr, settings
from tests.fake_google import CLIENT_ID, CLIENT_SECRET, REDIRECT, FakeGoogle
from tests.fake_supabase import PUB, SECRET, URL
from tests.helpers import API, link, open_wo, view
from tests.helpers import ptok

KEY = Fernet.generate_key().decode()
CAL = "/calendar/google"


def gset(**kw):
    return dict(google_client_id=CLIENT_ID, google_client_secret=CLIENT_SECRET, google_redirect_uri=REDIRECT, token_encryption_key=KEY, **kw)


class World:
    def __init__(self, fake, make_client, **kw):
        self.fake, self.g, self.kw = fake, FakeGoogle(), gset(**kw)
        from app.main import create_app
        from fastapi.testclient import TestClient
        self.c = TestClient(create_app(settings(**self.kw), fake.transport(), self.g.transport()), raise_server_exceptions=False)
        self.c.__enter__()
        self.vault = Vault(KEY)

    def close(self):
        self.c.__exit__(None, None, None)

    def start(self, who=A):
        r = self.c.post(f"{API}{CAL}/start", headers=hdr(who))
        assert r.status_code == 200, r.text
        return r.json()["auth_url"]

    def connect(self, who=A, **grant):
        url = self.start(who)
        code = self.g.grant(url, **grant)
        return self.c.post(f"{API}{CAL}/callback", json={"code": code, "state": self.g.auth_query["state"]}, headers=hdr(who))

    def status(self, who=A):
        r = self.c.get(f"{API}{CAL}", headers=hdr(who))
        assert r.status_code == 200, r.text
        return r.json()

    def work(self, capsys=None):
        rc = asyncio.run(run_calendar.run(settings(**self.kw), self.fake.transport(), self.g.transport()))
        return rc

    def conn(self, who=A):
        return next((r for r in self.fake.tables["calendar_connections"] if r["owner_id"] == who), None)

    def jobs(self, ap=None):
        return [j for j in self.fake.tables["calendar_jobs"] if ap is None or j["appointment_id"] == ap]

    def due(self):
        for j in self.fake.tables["calendar_jobs"]:
            if j["status"] == "pending":
                j["next_attempt_at"] = "2020-01-01T00:00:00+00:00"

    # appointments through the API, the customer through the portal
    def wo(self, who=A):
        self.w = open_wo(self.c, who)
        return self.w

    def appointment(self, w=None, minutes=60 * 24 * 10, who=A, **over):
        w = w or self.w
        start = datetime.now(timezone.utc).replace(second=0, microsecond=0) + timedelta(minutes=minutes)
        r = self.c.post(f"{API}/work-orders/{w['id']}/appointments", json={"kind": "work", "starts_at": z(start), **over}, headers=hdr(who))
        assert r.status_code == 201, r.text
        return r.json()

    def confirm(self, ap, w=None):
        tok = link(self.c, w or self.w)
        it = next(i for i in view(self.c, tok)["appointments"] if i["id"] == ap["id"])
        r = self.c.post(f"{API}/portal/appointments/{ap['id']}/response",
                        json={"version": it["version"], "view_hash": it["view_hash"], "response": "confirm"}, headers=ptok(tok))
        assert r.status_code == 200, r.text

    def row(self, ap):
        return next(a for a in self.fake.tables["appointments"] if a["id"] == ap["id"])

    def move(self, ap, minutes):
        start = datetime.fromisoformat(self.row(ap)["starts_at"]) + timedelta(minutes=minutes)
        r = self.c.post(f"{API}/appointments/{ap['id']}/reschedule", json={"version": self.row(ap)["version"], "starts_at": z(start)}, headers=hdr(A))
        assert r.status_code == 200, r.text

    def cancel(self, ap):
        r = self.c.post(f"{API}/appointments/{ap['id']}/cancel", json={"version": self.row(ap)["version"]}, headers=hdr(A))
        assert r.status_code == 200, r.text

    def event(self, ap):
        c = self.conn()
        return self.g.calendars.get(c["calendar_id"] if c else None, self.g.events()).get(event_id(ap["id"]))


@pytest.fixture
def world(fake):
    w = World(fake, None)
    yield w
    w.close()


@pytest.fixture
def ready(world):
    """Connected, with an open work order."""
    assert world.connect().status_code == 200
    world.wo()
    return world


def err(r, status, code):
    assert r.status_code == status and r.json()["error"]["code"] == code, r.text
    return r.json()["error"]["message"]


# ---------- settings ----------
def env(monkeypatch, **kw):
    for k in ("GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "GOOGLE_REDIRECT_URI", "TOKEN_ENCRYPTION_KEY"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("SUPABASE_URL", URL)
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", PUB)
    for k, v in kw.items():
        monkeypatch.setenv(k, v)
    return Settings.from_env()


FULL = {"GOOGLE_CLIENT_ID": "cid", "GOOGLE_CLIENT_SECRET": "csecret-VALUE", "GOOGLE_REDIRECT_URI": REDIRECT, "TOKEN_ENCRYPTION_KEY": KEY}


def test_settings_blank_means_off_and_full_means_on(monkeypatch):
    assert env(monkeypatch).calendar_enabled is False
    assert env(monkeypatch, **{k: "  " for k in FULL}).calendar_enabled is False  # blank lines copied from .env.example
    s = env(monkeypatch, **FULL)
    assert s.calendar_enabled
    assert "csecret-VALUE" not in repr(s) and KEY not in repr(s)  # secrets stay out of any log line


@pytest.mark.parametrize("drop", list(FULL))
def test_settings_partial_is_a_startup_error_naming_settings_only(monkeypatch, drop):
    with pytest.raises(RuntimeError) as e:
        env(monkeypatch, **{k: v for k, v in FULL.items() if k != drop})
    assert drop in str(e.value) and "csecret-VALUE" not in str(e.value) and KEY not in str(e.value)


@pytest.mark.parametrize("uri", ["http://app.example.test/cb", "https://app.example.test/cb#x", "https://app.example.test/cb?a=1",
                                 "ftp://app.example.test/cb", "https://", "javascript:alert(1)", "https://u:p@app.example.test/cb"])
def test_settings_redirect_uri_rules(monkeypatch, uri):
    with pytest.raises(RuntimeError) as e:
        env(monkeypatch, **{**FULL, "GOOGLE_REDIRECT_URI": uri})
    assert "GOOGLE_REDIRECT_URI" in str(e.value)


def test_settings_localhost_http_is_allowed_and_keys_are_validated(monkeypatch):
    assert env(monkeypatch, **{**FULL, "GOOGLE_REDIRECT_URI": "http://localhost:5173/cb"}).calendar_enabled
    for bad in ("not-a-key", "short", "a" * 44, ""):
        with pytest.raises(RuntimeError) as e:
            env(monkeypatch, **{**FULL, "TOKEN_ENCRYPTION_KEY": bad})
        assert "TOKEN_ENCRYPTION_KEY" in str(e.value) and (not bad or bad not in str(e.value))
    two = Fernet.generate_key().decode() + "," + KEY
    assert env(monkeypatch, **{**FULL, "TOKEN_ENCRYPTION_KEY": two}).calendar_enabled
    with pytest.raises(RuntimeError):
        env(monkeypatch, **{**FULL, "TOKEN_ENCRYPTION_KEY": KEY + ",junk"})


def test_feature_off_routes_answer_503_and_the_worker_says_so(fake, make_client, capsys):
    c = make_client()
    for method, path, body in (("post", "/start", None), ("post", "/callback", {"code": "x", "state": "y" * 43})):
        err(getattr(c, method)(f"{API}{CAL}{path}", **({"json": body} if body else {}), headers=hdr()), 503, "calendar_unavailable")
    r = c.get(f"{API}{CAL}", headers=hdr())
    assert r.status_code == 200 and r.json() == {"configured": False, "connected": False, "status": None, "connected_at": None, "last_error": None}
    r = c.delete(f"{API}{CAL}", headers=hdr())  # disconnecting still works: the token is deleted locally, nothing is revoked
    assert r.status_code == 200 and r.json() == {"disconnected": True, "revoked": False}
    assert asyncio.run(run_calendar.run(settings(), fake.transport())) == 0
    assert "calendar: not configured" in capsys.readouterr().out
    assert not [x for x in fake.log if "calendar" in x[1] and "disconnect" not in x[1]]  # nothing was asked of the database but the local delete


def test_routes_need_a_login(world):
    for m, p in (("post", "/start"), ("post", "/callback"), ("get", ""), ("delete", "")):
        assert getattr(world.c, m)(f"{API}{CAL}{p}").status_code == 401


# ---------- the vault ----------
def test_vault_encrypts_binds_to_the_owner_and_rotates():
    v = Vault(KEY)
    blob = v.seal(A, "refresh-token-123")
    assert "refresh-token-123" not in blob and blob != v.seal(A, "refresh-token-123")
    assert v.unseal(A, blob) == "refresh-token-123"
    with pytest.raises(GoogleError) as e:
        v.unseal(B, blob)  # moved to someone else's row
    assert e.value.code == "bad_token"
    for bad in (blob[:-4] + "AAAA", "", "x", blob.lower()):
        with pytest.raises(GoogleError):
            v.unseal(A, bad)
    new = Fernet.generate_key().decode()
    both = Vault(new + "," + KEY)
    assert both.unseal(A, blob) == "refresh-token-123"  # rotation: the old key still opens
    assert both.unseal(A, both.seal(A, "t")) == "t"
    with pytest.raises(GoogleError):
        Vault(new).unseal(A, blob)  # the old key removed: it no longer opens
    with pytest.raises(GoogleError):
        Vault(KEY).unseal(A, both.seal(A, "t"))  # sealed with the new key first
    for bad in ("", ",", "nope"):
        with pytest.raises(ValueError):
            Vault(bad)


# ---------- connecting ----------
def test_auth_url_is_exact(world):
    url = world.start()
    u = urlparse(url)
    assert (u.scheme, u.netloc, u.path) == ("https", "accounts.google.com", "/o/oauth2/v2/auth")
    q = parse_qs(u.query, keep_blank_values=True)
    assert all(len(v) == 1 for v in q.values())
    q = {k: v[0] for k, v in q.items()}
    assert q["scope"] == SCOPE == "https://www.googleapis.com/auth/calendar.app.created"
    assert (q["response_type"], q["access_type"], q["prompt"], q["include_granted_scopes"], q["code_challenge_method"]) == \
        ("code", "offline", "consent", "false", "S256")
    assert q["client_id"] == CLIENT_ID and q["redirect_uri"] == REDIRECT
    assert re.fullmatch(r"[A-Za-z0-9_\-]{43}", q["state"]) and re.fullmatch(r"[A-Za-z0-9_\-]{43}", q["code_challenge"])
    assert set(q) == {"client_id", "redirect_uri", "response_type", "scope", "access_type", "prompt", "include_granted_scopes", "state",
                      "code_challenge", "code_challenge_method"}
    assert CLIENT_SECRET not in url
    st = world.fake.tables["calendar_oauth_states"][0]
    assert st["state_hash"] != q["state"] and q["state"] not in json.dumps(st)  # only the hash is stored


def test_no_open_redirect_the_redirect_uri_is_fixed(world):
    r = world.c.post(f"{API}{CAL}/start", json={"redirect_uri": "https://evil.example/x"}, headers=hdr())
    assert parse_qs(urlparse(r.json()["auth_url"]).query)["redirect_uri"] == [REDIRECT]
    world.start()
    code = world.g.grant(world.start())
    err(world.c.post(f"{API}{CAL}/callback", json={"code": code, "state": world.g.auth_query["state"], "redirect_uri": "https://evil.example/x"},
                     headers=hdr()), 422, "validation_error")
    assert world.g.codes  # nothing was exchanged


def test_connect_stores_an_encrypted_token_and_creates_the_calendar(ready):
    c, g = ready, ready.g
    assert c.status() == {"configured": True, "connected": True, "status": "active", "connected_at": c.status()["connected_at"], "last_error": None}
    row = c.conn()
    refresh = next(iter(g.refresh_tokens))
    assert refresh not in row["token_encrypted"] and row["token_encrypted"] != refresh
    assert c.vault.unseal(A, row["token_encrypted"]) == refresh
    assert list(g.calendars) == [row["calendar_id"]]
    assert "token_encrypted" not in json.dumps(c.status()) and refresh not in json.dumps(c.status())
    exch = next(x for x in g.calls if x[2] == "/token")
    assert exch[4]["code_verifier"] and exch[4]["redirect_uri"] == REDIRECT
    sb = c.c.app.state.sb.for_user(__import__("tests.conftest", fromlist=["make_token"]).make_token(A))
    for params in ({}, {"select": "token_encrypted"}, {"select": "owner_id,token_encrypted"}):
        with pytest.raises(Exception) as e:
            asyncio.run(sb.select("calendar_connections", params))
        assert getattr(e.value, "status", None) == 403  # the token column is never readable by a user
    assert [a["action"] for a in c.fake.tables["audit_log"]] == ["calendar_connected"] and c.fake.tables["audit_log"][0]["details"] == {}


def test_csrf_foreign_replayed_expired_and_unknown_states(world):
    g = world.g
    url = world.start(A)
    state, code = None, g.grant(url)
    state = g.auth_query["state"]
    err(world.c.post(f"{API}{CAL}/callback", json={"code": code, "state": state}, headers=hdr(B)), 400, "invalid_state")  # another user's session
    assert world.conn(B) is None and world.conn(A) is None
    r = world.c.post(f"{API}{CAL}/callback", json={"code": code, "state": state}, headers=hdr(A))  # the attempt did not burn it
    assert r.status_code == 200
    code2 = g.grant(url)
    err(world.c.post(f"{API}{CAL}/callback", json={"code": code2, "state": state}, headers=hdr(A)), 400, "invalid_state")  # replay
    other = "A" * 43
    err(world.c.post(f"{API}{CAL}/callback", json={"code": code2, "state": other}, headers=hdr(A)), 400, "invalid_state")  # never issued
    url2 = world.start(A)
    code3 = g.grant(url2)
    for st in world.fake.tables["calendar_oauth_states"]:
        st["expires_at"] = "2020-01-01T00:00:00+00:00"
    err(world.c.post(f"{API}{CAL}/callback", json={"code": code3, "state": g.auth_query["state"]}, headers=hdr(A)), 400, "invalid_state")  # expired
    assert not [x for x in g.calls if x[2] == "/token" and x[4].get("code") == code3]  # Google was not asked


def test_missing_or_wrong_pkce_verifier_fails(world):
    url = world.start()
    code = world.g.grant(url)
    world.g.codes[code]["challenge"] = "A" * 43  # as if the challenge Google got did not match our verifier
    err(world.c.post(f"{API}{CAL}/callback", json={"code": code, "state": world.g.auth_query["state"]}, headers=hdr()), 400, "invalid_grant")
    assert world.conn() is None
    assert all(x[4].get("code_verifier") for x in world.g.calls if x[2] == "/token")


@pytest.mark.parametrize("scope", [SCOPE + " https://www.googleapis.com/auth/calendar", "https://www.googleapis.com/auth/calendar", "openid " + SCOPE, ""])
def test_scope_mismatch_is_refused_and_revoked(world, scope):
    r = world.connect(scope=scope)
    err(r, 400, "scope_missing")
    assert world.conn() is None and world.g.revoked and not world.g.calendars


def test_missing_refresh_token_is_refused_and_revoked(world):
    err(world.connect(refresh=False), 400, "no_refresh_token")
    assert world.conn() is None and len(world.g.revoked) == 1 and not world.g.calendars


@pytest.mark.parametrize("body", [{"code": "", "state": "A" * 43}, {"code": "x" * 513, "state": "A" * 43}, {"code": "a b", "state": "A" * 43},
                                  {"code": "a\n", "state": "A" * 43}, {"code": "ok", "state": "A" * 42}, {"code": "ok", "state": "A" * 44},
                                  {"code": "ok", "state": "A" * 42 + "+"}, {"code": "ok"}, {"state": "A" * 43}, {"code": 5, "state": "A" * 43},
                                  {"code": "ok", "state": "A" * 43, "extra": 1}, {"code": "<script>", "state": "A" * 43}])
def test_callback_input_is_validated(world, body):
    err(world.c.post(f"{API}{CAL}/callback", json=body, headers=hdr()), 422, "validation_error")
    assert not world.g.calls


def test_calendar_creation_failure_leaves_nothing_connected(world):
    url = world.start()
    code = world.g.grant(url)
    world.g.on(lambda m, p: p == "/calendar/v3/calendars", httpx.Response(500, json={"error": "LEAK-DETAIL"}))
    msg = err(world.c.post(f"{API}{CAL}/callback", json={"code": code, "state": world.g.auth_query["state"]}, headers=hdr()), 502, "calendar_failed")
    assert "LEAK" not in msg and world.conn() is None and len(world.g.revoked) == 1


# ---------- the worker ----------
def test_worker_insert_update_delete_and_idempotent_rerun(ready, capsys):
    c, ap = ready, None
    ap = c.appointment()
    assert c.work() == 0
    ev = c.event(ap)
    assert ev and ev["status"] == "tentative" and re.fullmatch(r"ma[0-9a-f]{32}", event_id(ap["id"])) and re.fullmatch(r"[0-9a-v]{5,1024}", event_id(ap["id"]))
    methods = [x[0] for x in c.g.calls if "/events" in x[2]]
    assert methods == ["PUT", "POST"]  # not there yet: insert with our id
    c.confirm(ap)
    c.g.calls.clear()
    assert c.work() == 0
    assert [x[0] for x in c.g.calls if "/events" in x[2]] == ["PUT"] and c.event(ap)["status"] == "confirmed"
    assert all(x[3].get("sendUpdates") == "none" for x in c.g.calls if "/events" in x[2])
    c.g.calls.clear()
    assert c.work() == 0 and not [x for x in c.g.calls if "/events" in x[2]]  # nothing due: no second write
    for j in c.jobs(ap["id"]):  # the same job run again changes nothing: one event, same content
        if j["status"] == "done":
            j["status"] = "pending"
    c.due()
    before = json.dumps(c.event(ap), sort_keys=True)
    assert c.work() == 0 and len(c.g.events()) == 1 and json.dumps(c.event(ap), sort_keys=True) == before
    c.cancel(ap)
    assert c.work() == 0 and c.event(ap)["status"] == "cancelled"
    assert [j["status"] for j in c.jobs(ap["id"])].count("pending") == 0
    assert "calendar:" in capsys.readouterr().out


def test_worker_409_on_insert_puts_again(ready):
    ap = ready.appointment()
    g = ready.g
    g.on(lambda m, p: m == "PUT" and "/events/" in p, httpx.Response(404, json={}))  # first PUT: not found
    g.calendars[next(iter(g.calendars))][event_id(ap["id"])] = {"status": "cancelled", "summary": "old"}  # a tombstone holds the id
    assert ready.work() == 0
    assert [x[0] for x in g.calls if "/events" in x[2]] == ["PUT", "POST", "PUT"]
    assert ready.event(ap)["status"] == "tentative" and ready.event(ap)["summary"] != "old"  # brought back with new content


@pytest.mark.parametrize("status", [404, 410])
def test_worker_delete_of_a_missing_event_is_success(ready, status):
    ap = ready.appointment()
    ready.cancel(ap)
    ready.g.on(lambda m, p: m == "DELETE", httpx.Response(status, json={}))
    assert ready.work() == 0
    assert [j["status"] for j in ready.jobs(ap["id"])][-1] == "done"


def test_worker_401_refreshes_once_then_succeeds(ready):
    ap = ready.appointment()
    ready.g.on(lambda m, p: m == "PUT", httpx.Response(401, json={"error": {"code": 401}}))
    assert ready.work() == 0
    assert ready.event(ap) and len([x for x in ready.g.calls if x[2] == "/token" and x[4]["grant_type"] == "refresh_token"]) == 2
    assert ready.jobs(ap["id"])[-1]["status"] == "done"


def test_worker_401_again_is_a_failure_not_a_loop(ready):
    ap = ready.appointment()
    ready.g.on(lambda m, p: m == "PUT", httpx.Response(401, json={}))
    ready.g.on(lambda m, p: m == "PUT", httpx.Response(401, json={}))
    assert ready.work() == 0
    assert [(j["status"], j["error_code"]) for j in ready.jobs(ap["id"])] == [("failed", "unauthorized")]


def test_worker_invalid_grant_needs_reconnect_and_never_touches_the_appointment(ready):
    ap = ready.appointment()
    ready.g.revoke_grant()
    before = json.dumps(ready.row(ap), sort_keys=True)
    assert ready.work() == 0
    assert [(j["status"], j["error_code"]) for j in ready.jobs(ap["id"])] == [("skipped", "reconnect")]
    assert ready.status()["status"] == "needs_reconnect" and ready.status()["last_error"] == "invalid_grant"
    assert json.dumps(ready.row(ap), sort_keys=True) == before
    ready.move(ap, 120)  # an appointment still works; the job is queued and skipped as 'reconnect' while the grant is broken
    assert ready.work() == 0 and not ready.event(ap)
    assert [(j["status"], j["error_code"]) for j in ready.jobs(ap["id"])][-1] == ("skipped", "reconnect")
    assert ready.connect().status_code == 200  # reconnecting queues the future appointments again
    assert ready.status()["status"] == "active" and [j for j in ready.jobs(ap["id"]) if j["status"] == "pending"]
    assert ready.work() == 0 and ready.event(ap)


@pytest.mark.parametrize("what,code", [(httpx.Response(500, json={"error": "LEAK-DETAIL"}), "server"), (httpx.Response(503, text="<html>"), "server"),
                                       (httpx.ReadTimeout("t"), "timeout"), (httpx.ConnectError("c"), "network"),
                                       (httpx.Response(403, json={"error": {"errors": [{"reason": "rateLimitExceeded"}]}}), "rate_limited"),
                                       (httpx.Response(429, json={}), "rate_limited")])
def test_worker_transient_errors_are_retried_later(ready, what, code, caplog):
    ap = ready.appointment()
    ready.g.on(lambda m, p: m == "PUT", what)
    assert ready.work() == 0
    j = ready.jobs(ap["id"])[-1]
    assert (j["status"], j["error_code"], j["attempts"]) == ("pending", code, 1) and not ready.event(ap)
    assert ready.work() == 0 and not ready.event(ap)  # backoff: not due yet
    ready.due()
    assert ready.work() == 0 and ready.event(ap) and ready.jobs(ap["id"])[-1]["status"] == "done"
    assert "LEAK-DETAIL" not in caplog.text and "<html>" not in caplog.text


def test_worker_other_client_errors_fail_without_retry(ready):
    ap = ready.appointment()
    ready.g.on(lambda m, p: m == "PUT", httpx.Response(400, json={"error": {"message": "bad"}}))
    assert ready.work() == 0
    assert [(j["status"], j["error_code"]) for j in ready.jobs(ap["id"])] == [("failed", "rejected")]
    ready.g.on(lambda m, p: True, httpx.Response(302, headers={"location": "https://evil.example/"}))  # a redirect is never followed
    ap2 = ready.appointment(minutes=60 * 24 * 11)
    assert ready.work() == 0
    assert [j["error_code"] for j in ready.jobs(ap2["id"])] == ["rejected"] and not any(x[1] == "evil.example" for x in ready.g.calls)


def test_worker_five_attempts_then_failed(ready):
    ap = ready.appointment()
    for _ in range(5):
        ready.g.on(lambda m, p: m == "PUT", httpx.Response(500, json={}))
        assert ready.work() == 0
        ready.due()
    assert [(j["status"], j["error_code"], j["attempts"]) for j in ready.jobs(ap["id"])] == [("failed", "server", 5)]


def test_worker_recreates_a_deleted_calendar(ready):
    ap = ready.appointment()
    ap2 = ready.appointment(minutes=60 * 24 * 12)
    old = ready.conn()["calendar_id"]
    ready.g.calendars.clear()  # the user deleted it in Google
    assert ready.work() == 0
    new = ready.conn()["calendar_id"]
    assert new != old and list(ready.g.calendars) == [new]
    ready.due()
    assert ready.work() == 0
    assert ready.event(ap) and ready.event(ap2)  # everything written again into the new calendar


def test_worker_tampered_or_moved_tokens_need_reconnect(ready):
    ap = ready.appointment()
    ready.conn()["token_encrypted"] = ready.conn()["token_encrypted"][:-6] + "AAAAAA"
    assert ready.work() == 0
    assert ready.status()["status"] == "needs_reconnect" and ready.status()["last_error"] == "bad_token" and not ready.g.calendars[next(iter(ready.g.calendars))]
    assert not [x for x in ready.g.calls if x[2] == "/token" and x[4]["grant_type"] == "refresh_token"]
    assert ready.jobs(ap["id"])[-1]["error_code"] == "reconnect"


def test_worker_ciphertext_of_another_owner_does_not_open(fake, world):
    assert world.connect(A).status_code == 200 and world.connect(B).status_code == 200
    world.wo()
    ap = world.appointment()
    world.conn(A)["token_encrypted"] = world.conn(B)["token_encrypted"]
    assert world.work() == 0
    assert world.status(A)["status"] == "needs_reconnect" and world.status(B)["status"] == "active" and not world.event(ap)


def test_refresh_token_rotation_is_stored_encrypted(ready):
    ready.g.rotate = True
    ready.appointment()
    old = ready.conn()["token_encrypted"]
    assert ready.work() == 0
    new = ready.conn()["token_encrypted"]
    assert new != old and ready.vault.unseal(A, new) in ready.g.refresh_tokens and ready.vault.unseal(A, new) != ready.vault.unseal(A, old)


def test_key_rotation_the_old_ciphertext_still_works(ready):
    ready.kw["token_encryption_key"] = Fernet.generate_key().decode() + "," + KEY  # a new key first, the old one kept
    ap = ready.appointment()
    assert ready.work() == 0 and ready.event(ap)


# ---------- the event ----------
def test_event_content_has_no_amounts_links_notes_or_tokens(ready):
    ready.fake.tables["customers"][0]["full_name"] = "דנה‮ <b>כהן</b>\n[evil](x.co/y) a.com"
    ready.fake.tables["customers"][0]["address"] = "x"
    tok = link(ready.c, ready.w)
    ap = ready.appointment(kind="diagnosis", net_amount="354", add_vat=True, note="הערה סודית-777")
    ready.fake.tables["work_orders"][0]["address"] = "רחוב​ הרצל 5/3 \x07 <i>דירה</i>\r\nשורה"
    ready.confirm(ap)
    assert ready.work() == 0
    ev = ready.event(ap)
    text = json.dumps({k: v for k, v in ev.items() if k not in ("id", "iCalUID")}, ensure_ascii=False)  # random hex: "354" can appear in it by chance
    for forbidden in ("354", "417", "הערה סודית", "777", "http", tok, "portal", "amount", "attendees", "extendedProperties", "conferenceData"):
        assert forbidden not in text, forbidden
    assert not re.search(r"[\x00-\x1f\x7f​-‏‪-‮<>]", ev["summary"] + ev.get("location", "") + ev["description"])
    assert ev["summary"].startswith("ביקור אבחון - ") and "a com" in ev["summary"] and "/" not in ev["summary"] and "x co" in ev["summary"]
    assert ev["description"] == "טלפון הלקוח: 050-123-4567"
    assert ev["visibility"] == "private" and ev["guestsCanModify"] is False and ev["guestsCanInviteOthers"] is False and ev["guestsCanSeeOtherGuests"] is False
    assert ev["status"] == "confirmed"
    assert ev["reminders"] == {"useDefault": False, "overrides": [{"method": "popup", "minutes": 1440}, {"method": "popup", "minutes": 180}]}
    start = datetime.fromisoformat(ev["start"]["dateTime"].replace("Z", "+00:00"))
    assert ev["start"]["timeZone"] == ev["end"]["timeZone"] == "Asia/Jerusalem" and ev["start"]["dateTime"].endswith("Z")
    assert start == datetime.fromisoformat(ready.row(ap)["starts_at"]) and (datetime.fromisoformat(ev["end"]["dateTime"].replace("Z", "+00:00")) - start).seconds == 3600


def test_event_body_unit_edges():
    base = {"starts_at": "2026-12-10T08:00:00+00:00", "duration_minutes": 90, "appointment_kind": "work", "appointment_status": "proposed",
            "customer_name": "", "customer_phone": "not a phone", "location": None, "day_before": False, "hours_before": None}
    b = event_body(base)
    assert b["summary"] == "ביקור לעבודה" and b["description"] == "" and "location" not in b and b["status"] == "tentative"
    assert b["reminders"] == {"useDefault": False, "overrides": []} and b["end"]["dateTime"] == "2026-12-10T09:30:00Z"
    assert event_body({**base, "hours_before": 23, "day_before": True})["reminders"]["overrides"][1]["minutes"] == 1380


# ---------- disconnect, isolation, logs, the story ----------
def test_disconnect_revokes_deletes_and_keeps_existing_events(ready):
    ap = ready.appointment()
    assert ready.work() == 0 and ready.event(ap)
    refresh = next(iter(ready.g.refresh_tokens))
    ap2 = ready.appointment(minutes=60 * 24 * 11)
    r = ready.c.delete(f"{API}{CAL}", headers=hdr())
    assert r.status_code == 200 and r.json() == {"disconnected": True, "revoked": True} and refresh in ready.g.revoked
    assert ready.conn() is None and ready.status()["connected"] is False
    assert refresh not in json.dumps(ready.fake.tables, default=str)
    assert ready.event(ap) and [j["error_code"] for j in ready.jobs(ap2["id"])] == ["disconnected"]  # events already written stay
    ready.cancel(ap)
    assert not [j for j in ready.jobs(ap["id"]) if j["status"] == "pending"]  # nothing queued any more
    assert ready.c.delete(f"{API}{CAL}", headers=hdr()).json() == {"disconnected": True, "revoked": False}  # again: nothing to revoke
    assert [a["details"] for a in ready.fake.tables["audit_log"] if a["action"] == "calendar_disconnected"][0] == {"revoked": True}


def test_disconnect_with_google_down_still_deletes_the_token(ready):
    ready.g.on(lambda m, p: p == "/revoke", httpx.ConnectError("down"))
    r = ready.c.delete(f"{API}{CAL}", headers=hdr())
    assert r.status_code == 200 and r.json() == {"disconnected": True, "revoked": False} and ready.conn() is None


def test_isolation_between_professionals(world):
    assert world.connect(A).status_code == 200
    assert world.status(B)["connected"] is False
    w = world.wo(B)
    ap = world.appointment(w=w, who=B)
    assert not world.jobs(ap["id"])  # B is not connected: nothing is written for B
    world.c.delete(f"{API}{CAL}", headers=hdr(B))
    assert world.conn(A) is not None
    assert world.connect(B).status_code == 200
    assert world.conn(A)["calendar_id"] != world.conn(B)["calendar_id"]
    assert world.work() == 0 and len(world.g.calendars[world.conn(B)["calendar_id"]]) == 1 and len(world.g.calendars[world.conn(A)["calendar_id"]]) == 0


def test_rate_limit(fake):
    w = World(fake, None, rate_limit_per_minute=9)
    try:
        codes = [w.c.post(f"{API}{CAL}/start", headers=hdr()).status_code for _ in range(12)]
        assert codes[0] == 200 and 429 in codes
    finally:
        w.close()


def test_logs_and_errors_hold_no_tokens_or_personal_data(ready, caplog):
    import logging
    caplog.set_level(logging.DEBUG)
    ready.fake.tables["customers"][0]["full_name"] = "דנה-סודית"
    ap = ready.appointment()
    ready.g.on(lambda m, p: m == "PUT", httpx.Response(500, json={"error": "LEAK-DETAIL token=at-123"}))
    ready.work()
    ready.due()
    ready.work()
    ready.g.rotate = True
    ready.move(ap, 90)
    ready.work()
    ready.c.delete(f"{API}{CAL}", headers=hdr())
    bad = ready.connect(scope="x")
    state = ready.g.auth_query["state"]
    secrets_ = [CLIENT_SECRET, KEY, SECRET, "דנה-סודית", "050-123-4567", state, "LEAK-DETAIL", *ready.g.refresh_tokens, *ready.g.access, *ready.g.revoked]
    text = caplog.text + bad.text + json.dumps(ready.fake.tables["audit_log"], default=str)
    for s in secrets_:
        assert s not in text, s[:6]


def test_story_connect_confirm_delay_reschedule_cancel(ready):
    ap = ready.appointment()
    assert ready.work() == 0
    ev = ready.event(ap)
    assert ev["status"] == "tentative"  # proposed: not yet confirmed by the customer
    ready.confirm(ap)
    assert ready.work() == 0 and ready.event(ap)["status"] == "confirmed"
    first = datetime.fromisoformat(ready.event(ap)["start"]["dateTime"].replace("Z", "+00:00"))
    ready.move(ap, 15)  # a delay inside the 30 minutes: still confirmed, the calendar follows
    assert ready.work() == 0
    ev = ready.event(ap)
    assert ev["status"] == "confirmed" and datetime.fromisoformat(ev["start"]["dateTime"].replace("Z", "+00:00")) == first + timedelta(minutes=15)
    ready.move(ap, 60 * 24)  # a real move: the customer must confirm again
    assert ready.work() == 0
    ev = ready.event(ap)
    assert ev["status"] == "tentative" and datetime.fromisoformat(ev["start"]["dateTime"].replace("Z", "+00:00")) == first + timedelta(minutes=15 + 1440)
    ready.cancel(ap)
    assert ready.work() == 0 and ready.event(ap)["status"] == "cancelled" and len(ready.g.events()) == 1
    assert [j["status"] for j in ready.jobs(ap["id"])].count("done") >= 4 and not [j for j in ready.jobs(ap["id"]) if j["status"] in ("pending", "running")]
    assert ready.work() == 0 and not [x for x in ready.g.calls[-1:] if x[2].startswith("/calendar/v3/calendars/") and x[0] != "DELETE"]


def test_a_calendar_failure_never_blocks_an_appointment(ready):
    ready.g.on(lambda m, p: True, httpx.ConnectError("down"))
    for _ in range(40):
        ready.g.on(lambda m, p: True, httpx.ConnectError("down"))
    ap = ready.appointment()
    ready.confirm(ap)
    ready.move(ap, 10)
    ready.cancel(ap)  # the API answers 200 for each step although Google is unreachable
    assert ready.row(ap)["status"] == "cancelled" and ready.work() == 0


# ---------- review fixes ----------
def test_run_time_budget_stops_new_jobs_and_defers_the_rest(ready, monkeypatch, capsys):
    from app.services import calendar_sync
    a1, a2 = ready.appointment(), ready.appointment(minutes=60 * 24 * 11)
    ticks = iter([0, 0, 0] + [10_000] * 50)  # start, before the claim, before the first job; then the budget is gone
    monkeypatch.setattr(calendar_sync, "_now", lambda: next(ticks))
    assert ready.work() == 0
    assert "deferred=1" in capsys.readouterr().out and len([a for a in (a1, a2) if ready.event(a)]) == 1
    assert sorted(j["status"] for j in ready.jobs()) == ["done", "running"]  # left for the database's reclaim, never written twice
    assert calendar_sync.BATCH == 10 and calendar_sync.BUDGET < 300


def test_access_tokens_are_cached_per_stored_token(ready):
    from app.services import calendar_sync
    from app.services.calendar_sync import Calendar
    from app.services.google_calendar import Google
    from app.services.supabase import SupabaseFactory
    ready.appointment()

    async def go():
        async with httpx.AsyncClient(transport=ready.fake.transport()) as h, httpx.AsyncClient(transport=ready.g.transport(), trust_env=False) as gh:
            f = SupabaseFactory(h, settings(**ready.kw))
            cal = Calendar(Google(gh, CLIENT_ID, CLIENT_SECRET, REDIRECT), ready.vault)
            row = (await f.service().rpc_rows("claim_calendar_jobs", {"p_limit": 5}))[0]
            tokens = {}
            assert await calendar_sync._job(f.service(), cal, row, tokens) == ("done", None)
            assert await calendar_sync._job(f.service(), cal, row, tokens) == ("done", None)  # same stored token: one refresh
            moved = {**row, "token_encrypted": ready.vault.seal(A, ready.vault.unseal(A, row["token_encrypted"]))}  # replaced token: a new refresh
            assert await calendar_sync._job(f.service(), cal, moved, tokens) == ("done", None)
    asyncio.run(go())
    assert len([x for x in ready.g.calls if x[2] == "/token" and x[4]["grant_type"] == "refresh_token"]) == 2


def test_a_rotated_token_that_cannot_be_saved_is_logged_and_the_job_still_runs(ready, caplog):
    ready.g.rotate = True
    ap = ready.appointment()
    old = ready.conn()["token_encrypted"]
    ready.fake.fail, ready.fake.fail_table = 500, "rpc/set_calendar_state"
    assert ready.work() == 0
    ready.fake.fail = None
    assert "calendar token rotation not saved" in caplog.text and ready.event(ap) and ready.conn()["token_encrypted"] == old
    assert not [t for t in ready.g.refresh_tokens if t in caplog.text]


def test_reconnect_overwrites_the_token_without_revoking_and_keeps_one_calendar(ready):
    old_refresh = ready.vault.unseal(A, ready.conn()["token_encrypted"])
    cal_id = ready.conn()["calendar_id"]
    ap = ready.appointment()
    assert ready.connect().status_code == 200
    assert ready.g.revoked == [] and not [x for x in ready.g.calls if x[2] == "/revoke"]  # nothing is revoked on a reconnect
    assert ready.conn()["calendar_id"] == cal_id and list(ready.g.calendars) == [cal_id]
    assert ready.vault.unseal(A, ready.conn()["token_encrypted"]) != old_refresh
    assert ready.work() == 0 and ready.event(ap)


def test_a_cancel_while_the_grant_was_broken_is_deleted_after_the_reconnect(ready):
    ap = ready.appointment()
    assert ready.work() == 0 and ready.event(ap)["status"] == "tentative"
    ready.g.revoke_grant()
    other = ready.appointment(minutes=60 * 24 * 11)
    assert ready.work() == 0 and ready.status()["status"] == "needs_reconnect"
    ready.cancel(ap)
    assert ready.work() == 0 and ready.event(ap)["status"] == "tentative"  # could not be written
    assert ready.connect().status_code == 200  # same calendar: the old event is reachable
    assert ready.work() == 0
    assert ready.event(ap)["status"] == "cancelled" and ready.event(other)["status"] == "tentative"


def test_changing_the_reminder_settings_updates_the_event(ready):
    ap = ready.appointment()
    ready.confirm(ap)
    assert ready.work() == 0
    r = ready.c.put(f"{API}/appointments/{ap['id']}/reminders", json={"day_before": False, "hours_before": 5}, headers=hdr())
    assert r.status_code == 200, r.text
    assert ready.work() == 0
    assert ready.event(ap)["reminders"]["overrides"] == [{"method": "popup", "minutes": 300}]


def test_google_client_ignores_the_environment_and_the_callback_documents_the_redirect_page(world):
    assert world.c.app.state.calendar.google.http._trust_env is False
    from app.api import calendar as api
    assert "no-referrer" in api.__doc__ and "replaceState" in api.__doc__


def test_a_failing_token_endpoint_is_not_a_broken_grant(ready):
    ap = ready.appointment()
    ready.g.on(lambda m, p: p == "/token", httpx.Response(500, json={}))
    assert ready.work() == 0
    assert ready.status()["status"] == "active" and (ready.jobs(ap["id"])[-1]["status"], ready.jobs(ap["id"])[-1]["error_code"]) == ("pending", "server")
    ready.due()
    assert ready.work() == 0 and ready.event(ap)


def test_an_expired_connection_keeps_a_reschedule_and_a_cancel_for_the_reconnect(ready):
    kept, gone = ready.appointment(), ready.appointment(minutes=60 * 24 * 11)
    assert ready.work() == 0 and ready.event(gone)
    ready.g.revoke_grant()  # what Google's 7 day limit looks like: invalid_grant on the next refresh
    ready.move(kept, 120)
    assert ready.work() == 0 and ready.status()["status"] == "needs_reconnect"
    r = ready.c.post(f"{API}/appointments/{gone['id']}/cancel", json={"version": ready.row(gone)["version"]}, headers=hdr())
    assert r.status_code == 200, r.text  # a broken connection never blocks a change
    assert ready.connect().status_code == 200 and ready.work() == 0
    assert ready.event(kept) and ready.status()["status"] == "active"
    assert ready.event(gone) is None or ready.event(gone).get("status") == "cancelled"
