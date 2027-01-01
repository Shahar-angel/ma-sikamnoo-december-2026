"""The local launcher: same-origin static frontend, /config.js without the secret, security headers, path safety, DEV-only start."""
import os
import re
import sys

import pytest
from fastapi.testclient import TestClient

import run_local
from app.main import create_app
from tests.conftest import SECRET_VALUE, settings
from tests.conftest import KEY, KID
from tests.fake_supabase import PUB, URL, FakeSupabase

PAGES = run_local.FRONTEND / "pages"


@pytest.fixture
def web(fake):
    s = settings()
    app = run_local.mount_frontend(create_app(s, fake.transport()), s)
    with TestClient(app, base_url="http://127.0.0.1:8080", raise_server_exceptions=False) as c:
        yield c


def test_config_js_has_public_values_only(web):
    r = web.get("/config.js")
    assert r.status_code == 200 and r.headers["content-type"].startswith("application/javascript")
    assert r.headers["cache-control"] == "no-store"
    assert r.text.startswith("window.MS_CONFIG=") and PUB in r.text and URL in r.text and '"/api/v1"' in r.text
    assert SECRET_VALUE not in r.text and "secret" not in r.text.lower()


def test_security_headers_on_static_pages(web):
    for path in ("/pages/login.html", "/css/base.css", "/js/api.js", "/config.js"):
        h = web.get(path).headers
        csp = h["content-security-policy"]
        assert "default-src 'self'" in csp and f"connect-src 'self' {URL}" in csp and "frame-ancestors 'none'" in csp
        assert "'unsafe-inline'" not in csp and "script-src" not in csp  # scripts and styles fall back to 'self' only
        assert h["referrer-policy"] == "no-referrer" and h["x-content-type-options"] == "nosniff"


def test_service_worker_and_manifest_are_served_from_the_root_under_the_strict_policy(web):
    sw = web.get("/sw.js")
    assert sw.status_code == 200 and sw.headers["content-type"].startswith("text/javascript") and sw.headers["cache-control"] == "no-store"
    assert "caches." not in sw.text and "fetch" not in sw.text.replace("showNotification", "")  # no offline copy of the app, no request interception
    m = web.get("/manifest.webmanifest")
    assert m.status_code == 200 and m.headers["content-type"].startswith("application/manifest+json")
    data = m.json()
    assert data["dir"] == "rtl" and data["lang"] == "he" and data["start_url"] == "/pages/start.html" and data["id"] == "/pages/home.html" and data["display"] == "standalone"
    for icon in data["icons"]:
        assert web.get(icon["src"]).status_code == 200
    assert "script-src" not in sw.headers["content-security-policy"] and "worker-src" not in sw.headers["content-security-policy"]  # falls back to default-src 'self'


def test_root_redirects_to_home(web):
    r = web.get("/", follow_redirects=False)
    assert r.status_code == 307 and r.headers["location"] == "/pages/home.html"


def test_api_still_works_on_the_same_origin(web):
    assert web.get("/health").json() == {"status": "ok"}
    assert web.get("/api/v1/profile").status_code == 401  # no token: the API's own answer, not a static one


@pytest.mark.parametrize("path", ["/nothing", "/pages/nope.html", "/SPEC.md", "/tests/fixtures/components.html", "/fixtures/components.html", "/.git/config", "/backend/run_local.py"])
def test_unknown_paths_404(web, path):
    r = web.get(path)
    assert r.status_code == 404 and r.json()["error"]["code"] == "not_found"


@pytest.mark.parametrize("path", ["/pages/%2e%2e/SPEC.md", "/pages/..%2fSPEC.md", "/pages/%2e%2e%2fSPEC.md", "/css/..%5c..%5cSPEC.md",
                                  "/pages/%252e%252e/SPEC.md", "/js/%2e%2e/%2e%2e/backend/run_local.py"])
def test_path_traversal_blocked(web, path):
    r = web.get(path)
    assert r.status_code == 404 and "MS_CONFIG" not in r.text and "run_local" not in r.text and "אפיון" not in r.text


@pytest.mark.parametrize("path", ["/pages/login.html", "/pages/nope.html", "/config.js", "/css/base.css"])
def test_post_to_static_is_405_without_echo(web, path):
    r = web.post(path, data={"password": "hunter2-secret"})
    assert r.status_code == 405 and r.json()["error"]["code"] == "method_not_allowed" and "hunter2" not in r.text


def test_forms_post(web):
    for p in PAGES.glob("*.html"):
        t = p.read_text(encoding="utf-8")
        for form in re.findall(r"<form[^>]*>", t):
            assert 'method="post"' in form, p.name


@pytest.mark.parametrize("host", ["evil.example", "127.0.0.1.evil.example", "evil.example:8080"])
def test_foreign_host_rejected(web, host):
    for path in ("/config.js", "/pages/login.html", "/"):
        r = web.get(path, headers={"Host": host}, follow_redirects=False)
        assert r.status_code == 400 and "MS_CONFIG" not in r.text and "location" not in r.headers


def test_trusted_hosts_work_and_redirect_stays_local(web):
    for host in ("127.0.0.1:8080", "localhost:8080", "localhost"):
        assert web.get("/config.js", headers={"Host": host}).status_code == 200
    assert web.get("/", headers={"Host": "localhost:8080"}, follow_redirects=False).headers["location"] == "/pages/home.html"  # relative, no host


def test_api_responses_get_anti_framing_headers(web):
    for path in ("/api/v1/profile", "/health"):
        h = web.get(path).headers
        assert h["x-content-type-options"] == "nosniff" and h["x-frame-options"] == "DENY" and "frame-ancestors 'none'" in h["content-security-policy"]


def test_binds_to_loopback_only():
    assert run_local.HOST == "127.0.0.1" and run_local.PORT == 8080


def _main(monkeypatch, tmp_path, url, capsys):
    f = tmp_path / "settings.txt"
    f.write_text(f"SUPABASE_URL={url}\nSUPABASE_PUBLISHABLE_KEY=pub\nSUPABASE_SECRET_KEY={SECRET_VALUE}\n", encoding="utf-8")
    monkeypatch.setattr(os, "environ", {})
    monkeypatch.setattr(sys, "argv", ["run_local.py", str(f)])
    code = run_local.main()
    return code, capsys.readouterr().out


def test_refuses_non_dev_project_without_printing_values(monkeypatch, tmp_path, capsys):
    code, out = _main(monkeypatch, tmp_path, "https://aychxsyqkeqfldkhqngc.supabase.co", capsys)
    assert code == 2 and "not the DEV project" in out and "aychxsyqkeqfldkhqngc" not in out and SECRET_VALUE not in out


def test_missing_settings_print_names_only(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(os, "environ", {})
    monkeypatch.setattr(sys, "argv", ["run_local.py", str(tmp_path / "none.txt")])
    assert run_local.main() == 2
    out = capsys.readouterr().out
    assert "SUPABASE_URL" in out and "SUPABASE_SECRET_KEY" in out


def test_dev_start_binds_loopback(monkeypatch, tmp_path, capsys):
    import uvicorn
    seen = {}
    monkeypatch.setattr(uvicorn, "run", lambda app, **kw: seen.update(kw))
    code, out = _main(monkeypatch, tmp_path, f"https://{run_local.DEV_REF}.supabase.co", capsys)
    assert code == 0 and seen["host"] == "127.0.0.1" and seen["port"] == 8080 and SECRET_VALUE not in out


# ---- static rules for the frontend sources ----
SOURCES = [p for d in ("pages", "js", "css") for p in (run_local.FRONTEND / d).iterdir() if p.is_file()]


def test_frontend_never_uses_innerhtml_or_external_urls():
    for p in SOURCES:
        t = p.read_text(encoding="utf-8")
        assert not re.search(r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|\beval\(", t), p.name
        assert not re.search(r"(src|href)=\"https?://|url\(https?://|@import", t), p.name


def test_every_page_has_the_shell():
    for p in PAGES.glob("*.html"):
        t = p.read_text(encoding="utf-8")
        assert t.count("<h1") == 1 and '<html lang="he" dir="rtl">' in t and "<main" in t, p.name
        assert 'href="#main"' in t and "<title>" in t, p.name
        if p.name != "accessibility.html":
            assert 'href="/pages/accessibility.html"' in t and 'role="status"' in t and 'role="alert"' in t, p.name


def test_only_signed_in_screens_may_be_framed_and_only_with_the_voice_agent_on():
    """The agent keeps the conversation while screens change by showing them in a frame of the same site."""
    def headers(path, **kw):
        s = settings(**kw)
        c = TestClient(run_local.mount_frontend(create_app(s, FakeSupabase(KEY.public_key(), KID).transport()), s), base_url="http://127.0.0.1")
        r = c.get(path)
        assert r.status_code == 200
        return r.headers["x-frame-options"], "frame-ancestors 'self'" in r.headers["content-security-policy"]

    on = {"live_voice": True, "openai_api_key": "sk-test"}
    for path in ("/pages/home.html", "/pages/job.html", "/pages/profile.html"):
        assert headers(path, **on) == ("SAMEORIGIN", True)
        assert headers(path) == ("DENY", False)  # off: exactly as before
    for path in ("/pages/login.html", "/pages/portal.html", "/pages/stop.html", "/pages/terms.html", "/pages/forgot.html"):
        assert headers(path, **on) == ("DENY", False)


def test_the_agents_own_calls_pass_the_host_check(fake):
    """The agent calls the app's routes in process; with the pages mounted only known hosts are served."""
    from tests.agent_helpers import Talk, live_on
    s = settings()
    app = run_local.mount_frontend(create_app(s, fake.transport()), s, hosts=["app.example.co"])
    with TestClient(app, base_url="http://app.example.co") as c:
        live_on(c, None)
        fake.tables["profiles"].clear()
        assert "איך קוראים לכם" in Talk(c).send(start=True)["say"]
