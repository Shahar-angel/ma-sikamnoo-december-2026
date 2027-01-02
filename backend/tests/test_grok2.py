"""Grok review of 13.12, batch 2 (backend): proxy trust, separate limiters, durable daily caps, logs, headers, portal contact and link lifetime, site config, the purge."""
import json
import logging
from datetime import datetime, timedelta, timezone

import pytest

import serve
from app.api import ai as ai_api
from app.core import logs
from app.core.config import Settings
from app.core.ratelimit import MAX_KEYS
from app.services import stt
from tests.conftest import A, hdr, settings
from tests.fake_supabase import PUB, URL
from tests.helpers import API, link, open_wo, post, ptok, view
from tests.test_stt import up, with_fake


# ---- G-11 ----
def test_serve_does_not_let_uvicorn_trust_forwarded_for(monkeypatch):
    seen = {}
    monkeypatch.setattr("uvicorn.run", lambda app, **kw: seen.update(kw))
    for k, v in (("SUPABASE_URL", URL), ("SUPABASE_PUBLISHABLE_KEY", PUB), ("SUPABASE_SECRET_KEY", "s")):
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("TRUST_PROXY", raising=False)
    assert serve.main() == 0
    assert seen["proxy_headers"] is False and "forwarded_allow_ips" not in seen  # request.client stays the proxy; client_ip() reads the rightmost entry
    import os
    assert os.environ["TRUST_PROXY"] == "true"


def test_a_spoofed_leftmost_forwarded_for_does_not_move_the_limit(make_client):
    c = make_client(rate_limit_per_minute=2, trust_proxy=True)
    codes = [c.get(f"{API}/profile", headers={"X-Forwarded-For": f"{i}.{i}.{i}.{i}, 7.7.7.7"}).status_code for i in range(3)]
    assert codes == [401, 401, 429]  # the rightmost (our proxy's) entry is the key


def test_user_and_token_buckets_cannot_be_flushed_by_anonymous_ip_traffic(client):
    st = client.app.state
    assert len({id(st.limiter), id(st.user_limiter), id(st.portal_limiter), id(st.token_limiter)}) == 4
    st.user_limiter.hit(f"user:{A}")
    for i in range(MAX_KEYS + 50):
        st.limiter.hit(f"ip:{i}")
    assert f"user:{A}" in st.user_limiter.hits


# ---- G-12 ----
def test_daily_cap_is_in_the_database_and_survives_a_new_process(make_client, fake):
    fake.usage[f"ai:{A}"] = ai_api.AI_USER_DAILY  # yesterday's server already used the allowance: this one starts with an empty memory
    c = make_client()
    r = post(c, "/ai/propose-work-order", {"text": "דנה נזילה בברז"})
    assert r.status_code == 429 and r.json()["error"]["code"] == "rate_limited"


def test_global_daily_cap_for_the_model(make_client, fake):
    fake.usage["ai:all"] = ai_api.AI_GLOBAL_DAILY
    assert post(make_client(), "/ai/propose-work-order", {"text": "דנה נזילה בברז"}).status_code == 429


def test_without_the_database_the_in_memory_caps_still_decide(fake):
    from fastapi.testclient import TestClient
    from app.main import create_app
    from tests.conftest import KEY  # noqa: F401
    from tests.fake_supabase import PUB as P, URL as U
    c = TestClient(create_app(Settings(supabase_url=U, publishable_key=P), fake.transport()), raise_server_exceptions=False)
    with c:
        assert post(c, "/ai/propose-work-order", {"text": "דנה נזילה בברז"}).status_code == 201  # no service key: not asked, not blocked


def test_a_refused_transcription_does_not_use_the_quota(client, fake):
    with_fake(client)
    client.app.state.ai_limiters = ()
    import asyncio
    sem = asyncio.Semaphore(1)
    client.app.state.stt_slots = sem
    asyncio.new_event_loop().run_until_complete(sem.acquire())
    assert up(client).status_code == 503
    assert not [k for k in fake.usage if k.startswith("stt:")] and client.app.state.stt_limiters[1].hits == {}  # 503 cost nothing
    client.app.state.stt_slots = asyncio.Semaphore(1)
    assert up(client).status_code == 200
    assert fake.usage[f"stt:{A}"] == 1 and fake.usage["stt:all"] == 1


def test_stt_daily_cap_in_the_database(client, fake):
    with_fake(client)
    client.app.state.ai_limiters = ()
    fake.usage[f"stt:{A}"] = stt.USER_DAILY
    assert up(client).status_code == 429


# ---- G-16 ----
def test_logs_are_one_json_line_with_the_message_only(capsys):
    logs.setup()
    try:
        try:
            raise ValueError("secret 050-1234567")
        except ValueError:
            logging.getLogger("app").error("stt failed error=%s", "ValueError", exc_info=True)  # a traceback would quote the value
        logging.getLogger("app").info("hello")
        out = capsys.readouterr().out.strip().splitlines()
        rows = [json.loads(x) for x in out]
        assert [r["level"] for r in rows] == ["ERROR", "INFO"] and rows[0]["msg"] == "stt failed error=ValueError"
        assert "050-1234567" not in "".join(out) and "Traceback" not in "".join(out)
    finally:
        app = logging.getLogger("app")
        app.handlers, app.propagate, app.level = [], True, logging.NOTSET


# ---- G-28 ----
def test_portal_does_not_send_the_customer_phone_but_the_hash_still_covers_it(client, fake):
    from tests.test_portal import scenario
    w, a, p, c, tok = scenario(client)
    v = view(client, tok)
    assert set(v["customer"]) == {"full_name", "address"} and fake.tables["customers"][0]["phone"] not in json.dumps(v, ensure_ascii=False)
    cust = fake.tables["customers"][0]
    h1 = v["agreements"][0]["view_hash"]
    cust["phone"] = "050-999-9999"
    assert view(client, tok)["agreements"][0]["view_hash"] != h1  # a changed phone still changes what was "shown"


def test_links_stop_14_days_after_completion_and_new_ones_too(client, fake):
    w = open_wo(client)
    tok = link(client, w)
    row = _link(fake)
    assert (datetime.fromisoformat(row["expires_at"]) - datetime.now(timezone.utc)).days >= 29
    assert post(client, f"/work-orders/{w['id']}/complete").status_code == 200
    left = datetime.fromisoformat(row["expires_at"]) - datetime.now(timezone.utc)
    assert timedelta(days=13) < left <= timedelta(days=14)
    assert view(client, tok)["expires_at"]
    tok2 = link(client, w)  # a link made after completion is capped as well
    row2 = [t for t in fake.tables["portal_tokens"] if t["revoked_at"] is None and t["kind"] == "link"][-1]
    assert timedelta(days=13) < datetime.fromisoformat(row2["expires_at"]) - datetime.now(timezone.utc) <= timedelta(days=14)
    assert tok2


def test_last_used_is_written_at_most_once_a_minute(client, fake):
    w = open_wo(client)
    tok = link(client, w)
    row = _link(fake)
    assert row["last_used_at"] is None
    view(client, tok)
    first = row["last_used_at"]
    assert first
    view(client, tok)
    assert row["last_used_at"] == first  # within a minute: no second write
    row["last_used_at"] = (datetime.now(timezone.utc) - timedelta(minutes=2)).isoformat()
    old = row["last_used_at"]
    view(client, tok)
    assert row["last_used_at"] != old


# ---- G-27 / G-09 ----
def test_security_headers_hsts_and_permissions_policy(web):
    h = web.get("/pages/login.html").headers
    assert h["strict-transport-security"] == "max-age=31536000; includeSubDomains"
    assert h["permissions-policy"] == "microphone=(self), camera=(), geolocation=(), payment=()"


@pytest.fixture
def web(fake):
    import run_local
    from fastapi.testclient import TestClient
    from app.main import create_app
    s = settings()
    app = run_local.mount_frontend(create_app(s, fake.transport()), s)
    with TestClient(app, base_url="http://127.0.0.1:8080", raise_server_exceptions=False) as c:
        yield c


def _env(monkeypatch, **kw):
    for k, v in {"SUPABASE_URL": URL, "SUPABASE_PUBLISHABLE_KEY": PUB, **kw}.items():
        monkeypatch.setenv(k, v)


def test_site_details_come_from_the_environment_into_config_js(monkeypatch, web):
    import run_local
    _env(monkeypatch, A11Y_COORDINATOR_NAME="רכז בדוי", A11Y_COORDINATOR_EMAIL="a11y@example.test", A11Y_RESPONSE_DAYS="10", OPERATOR_NAME="מפעיל בדוי")
    js = run_local.config_js(Settings.from_env())
    cfg = json.loads(js.removeprefix("window.MS_CONFIG=").rstrip(";\n"))
    assert cfg["site"]["a11y"] == {"name": "רכז בדוי", "email": "a11y@example.test", "phone": "", "auditDate": "", "updatedDate": "", "responseDays": 10}
    assert cfg["site"]["operator"]["name"] == "מפעיל בדוי"
    assert '"responseDays": 14' in web.get("/config.js").text  # the default answer time


def test_production_refuses_to_start_with_placeholders_but_dev_does_not(monkeypatch, capsys):
    _env(monkeypatch, SUPABASE_SECRET_KEY="s")
    assert Settings.from_env().production_gaps() == []  # ENV unset: placeholders allowed until the commercial launch
    _env(monkeypatch, ENV="production")
    assert "A11Y_COORDINATOR_NAME" in Settings.from_env().production_gaps()
    monkeypatch.setattr("uvicorn.run", lambda *a, **k: pytest.fail("must not start"))
    assert serve.main() == 2 and "A11Y_COORDINATOR_EMAIL" in capsys.readouterr().out
    full = dict(A11Y_COORDINATOR_NAME="n", A11Y_COORDINATOR_EMAIL="e@example.test", A11Y_COORDINATOR_PHONE="1", A11Y_AUDIT_DATE="1.1.2027", A11Y_UPDATED_DATE="1.1.2027",
                OPERATOR_NAME="o", OPERATOR_EMAIL="o@example.test")
    _env(monkeypatch, **full)
    assert Settings.from_env().production_gaps() == []


def test_response_days_and_retention_are_validated(monkeypatch):
    _env(monkeypatch, A11Y_RESPONSE_DAYS="0")
    with pytest.raises(RuntimeError):
        Settings.from_env()
    _env(monkeypatch, A11Y_RESPONSE_DAYS="14", RETENTION_FILES_DAYS="abc")
    with pytest.raises(ValueError):
        Settings.from_env()
    _env(monkeypatch, RETENTION_FILES_DAYS="")
    assert Settings.from_env().retention_files_days == 0


def test_the_accessibility_page_has_no_stray_placeholder():
    from pathlib import Path
    html = (Path(serve.__file__).parent.parent / "frontend" / "pages" / "accessibility.html").read_text(encoding="utf-8")
    import re
    ids = set(re.findall(r'<span id="([a-z-]+)"[^>]*class="todo', html)) | set(re.findall(r'class="todo[^"]*"[^>]*id="([a-z-]+)"', html))
    assert len(re.findall(r'class="todo', html)) == len(ids) and ids <= {"ac-name", "ac-mail", "ac-phone", "ac-audit", "ac-updated"}  # only what the site config fills
    assert "5 ימי עבודה" not in html


# ---- G-03: the storage purge ----
def _file(client, fake, w, age_days, mime="audio/webm"):
    path = f"{A}/{w['id']}/{__import__('uuid').uuid4()}.webm"
    fake.objects[path] = (b"x", mime)
    row = {"id": str(__import__("uuid").uuid4()), "owner_id": A, "work_order_id": w["id"], "event_id": None, "file_name": "r", "file_type": mime, "storage_path": path,
           "transcription_text": None, "purged_at": None, "created_at": (datetime.now(timezone.utc) - timedelta(days=age_days)).isoformat()}
    fake.tables["attachments"].append(row)
    return row


def test_purge_is_off_without_a_retention_setting(client, fake, capsys):
    import asyncio, run_purge
    w = open_wo(client)
    old = _file(client, fake, w, 900)
    assert asyncio.run(run_purge.run(settings(), fake.transport())) == 0
    assert "off" in capsys.readouterr().out and old["storage_path"] in fake.objects and old["purged_at"] is None


def test_purge_deletes_old_recordings_and_photos_only_and_marks_the_rows(client, fake, capsys):
    import asyncio, run_purge
    w = open_wo(client)
    old, young = _file(client, fake, w, 100), _file(client, fake, w, 5)
    pdf = _file(client, fake, w, 900, "application/pdf")
    done = _file(client, fake, w, 500)
    done["purged_at"] = "2026-01-01T00:00:00+00:00"
    assert asyncio.run(run_purge.run(settings(retention_files_days=30), fake.transport())) == 0
    assert old["storage_path"] not in fake.objects and old["purged_at"]
    assert young["storage_path"] in fake.objects and young["purged_at"] is None and pdf["storage_path"] in fake.objects and pdf["purged_at"] is None
    assert "purged=1" in capsys.readouterr().out
    assert [a["action"] for a in fake.tables["audit_log"]][-1] == "file_purged"
    assert asyncio.run(run_purge.run(settings(retention_files_days=30), fake.transport())) == 0  # nothing left to do
    assert "purged=0" in capsys.readouterr().out


def test_the_dockerfile_ships_the_workers_and_not_the_live_test_runner():
    from pathlib import Path
    d = (Path(serve.__file__).parent.parent / "Dockerfile").read_text(encoding="utf-8")
    for f in ("run_calendar.py", "run_reminders.py", "run_purge.py", "serve.py", "run_local.py"):
        assert f in d
    assert "run_live_tests" not in d and "--require-hashes" in d  # the image installs only the hashed lock file


# ---- G-02: the acceptance of the terms ----
def test_terms_are_not_accepted_until_the_professional_accepts_the_current_version(client, fake):
    from app.api.terms import VERSION
    r = client.get(f"{API}/terms", headers=hdr())
    assert r.json() == {"version": VERSION, "accepted": False, "accepted_at": None}
    assert client.get(f"{API}/terms", headers=hdr("00000000-0000-4000-8000-0000000000bb")).json()["accepted"] is False
    r = client.post(f"{API}/terms", json={"version": VERSION}, headers=hdr())
    assert r.status_code == 200 and r.json()["accepted"] is True and r.json()["accepted_at"]
    again = client.post(f"{API}/terms", json={"version": VERSION}, headers=hdr()).json()["accepted_at"]
    assert again == r.json()["accepted_at"] and len(fake.tables["terms_acceptances"]) == 1  # once: the first time stands
    from tests.conftest import B
    assert client.get(f"{API}/terms", headers=hdr(B)).json()["accepted"] is False  # never another professional's


def test_an_old_or_odd_version_cannot_be_recorded_and_no_auth_is_401(client):
    assert client.post(f"{API}/terms", json={"version": "2020-01-01"}, headers=hdr()).status_code == 409
    assert client.post(f"{API}/terms", json={"version": "<b>x</b>", "extra": 1}, headers=hdr()).status_code == 422
    assert client.get(f"{API}/terms").status_code == 401 and client.post(f"{API}/terms", json={"version": "x"}).status_code == 401


def _link(fake):  # the first job link: an app invite (docs/CUSTOMER_SYNC.md) may be the row before it
    return next(t for t in fake.tables["portal_tokens"] if t["kind"] == "link")
