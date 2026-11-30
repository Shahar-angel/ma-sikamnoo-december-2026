import logging

import pytest

from app.core.config import Settings
from tests.conftest import ORIGIN, SECRET_VALUE, hdr, settings
from tests.test_auth import err
from tests.test_api import CUST


def test_health_no_auth(client):
    assert client.get("/health").json() == {"status": "ok"}


def test_404_405_format_and_no_docs(client):
    err(client.get("/nope"), 404, "not_found")
    err(client.delete("/health"), 405, "method_not_allowed")
    err(client.get("/docs"), 404, "not_found")
    err(client.get("/openapi.json"), 404, "not_found")
    err(client.delete("/api/v1/customers", headers=hdr()), 405, "method_not_allowed")


def test_unhandled_500_is_generic_and_log_has_no_data(client, caplog, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("tok=SECRET-TOKEN customer=דנה-כהן")
    monkeypatch.setattr("app.api.customers.CustomerOut.model_validate", boom)
    caplog.set_level(logging.DEBUG)
    assert client.post("/api/v1/customers", json=CUST, headers=hdr()).status_code == 201
    r = client.get("/api/v1/customers", headers=hdr())
    err(r, 500, "internal_error")
    assert "SECRET-TOKEN" not in r.text
    assert "SECRET-TOKEN" not in caplog.text and "דנה" not in caplog.text and "Bearer" not in caplog.text


@pytest.mark.parametrize("fail,status,code", [
    ("timeout", 504, "upstream_timeout"), ("down", 502, "upstream_error"), (500, 502, "upstream_error"),
    ("garbage", 502, "upstream_error"), (401, 401, "unauthorized"),
])
def test_upstream_failures(client, fake, caplog, fail, status, code):
    caplog.set_level(logging.DEBUG)
    fake.fail = fail
    r = client.get("/api/v1/customers", headers=hdr())
    err(r, status, code)
    assert "secret-detail" not in r.text and "internal" not in r.text
    assert "secret-detail" not in caplog.text and "Bearer" not in caplog.text


@pytest.mark.parametrize("status,code,exp", [(409, "23505", "conflict"), (409, "23503", "invalid_reference"), (400, "23514", "validation_error"),
                                             (403, "42501", "forbidden"), (400, "P0001", "conflict"), (404, "", "not_found")])
def test_upstream_error_mapping(client, fake, status, code, exp):
    fake.fail = (status, code)
    r = client.post("/api/v1/customers", json=CUST, headers=hdr())
    assert r.json()["error"]["code"] == exp and "secret-detail" not in r.text


def test_secrets_not_in_repr_or_output(client, caplog):
    caplog.set_level(logging.DEBUG)
    s = settings()
    assert SECRET_VALUE not in repr(s) and "pub-key-for-tests" not in repr(s) and SECRET_VALUE not in str(s)
    client.get("/api/v1/customers", headers=hdr())
    client.get("/api/v1/customers")
    assert SECRET_VALUE not in caplog.text and "pub-key-for-tests" not in caplog.text


def test_cors(client):
    r = client.options("/api/v1/customers", headers={"Origin": ORIGIN, "Access-Control-Request-Method": "POST",
                                                     "Access-Control-Request-Headers": "authorization,content-type"})
    assert r.headers["access-control-allow-origin"] == ORIGIN
    r = client.options("/api/v1/customers", headers={"Origin": "https://evil.test", "Access-Control-Request-Method": "POST"})
    assert "access-control-allow-origin" not in r.headers
    assert "access-control-allow-origin" not in client.get("/health", headers={"Origin": "https://evil.test"}).headers


def test_config_from_env(monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "https://p.supabase.test/")
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "dummy")
    monkeypatch.setenv("ALLOWED_ORIGINS", "https://a.test, https://b.test/")
    s = Settings.from_env()
    assert s.supabase_url == "https://p.supabase.test" and s.allowed_origins == ("https://a.test", "https://b.test")
    monkeypatch.setenv("ALLOWED_ORIGINS", "*")
    with pytest.raises(RuntimeError):
        Settings.from_env()
    monkeypatch.setenv("ALLOWED_ORIGINS", "")
    monkeypatch.setenv("SUPABASE_URL", "http://evil.test")
    with pytest.raises(RuntimeError):
        Settings.from_env()
    monkeypatch.delenv("SUPABASE_PUBLISHABLE_KEY")
    monkeypatch.setenv("SUPABASE_URL", "https://p.test")
    with pytest.raises(RuntimeError, match="SUPABASE_PUBLISHABLE_KEY"):
        Settings.from_env()


@pytest.mark.parametrize("name,attr,default", [("RATE_LIMIT_PER_MINUTE", "rate_limit_per_minute", 120),
                                               ("PORTAL_TOKEN_DAYS", "portal_token_days", 30),
                                               ("AI_ENGINE", "ai_engine", "mock")])
@pytest.mark.parametrize("blank", ["", "   ", "\t"])
def test_blank_setting_falls_back_to_default(monkeypatch, name, attr, default, blank):
    monkeypatch.setenv("SUPABASE_URL", "https://p.supabase.test")
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "dummy")
    monkeypatch.setenv(name, blank)
    assert getattr(Settings.from_env(), attr) == default


@pytest.mark.parametrize("name", ["RATE_LIMIT_PER_MINUTE", "PORTAL_TOKEN_DAYS"])
def test_invalid_number_still_fails(monkeypatch, name):
    monkeypatch.setenv("SUPABASE_URL", "https://p.supabase.test")
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "dummy")
    monkeypatch.setenv(name, "abc")
    with pytest.raises(ValueError):
        Settings.from_env()


def test_portal_token_days_range_still_checked(monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "https://p.supabase.test")
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "dummy")
    monkeypatch.setenv("PORTAL_TOKEN_DAYS", "0")
    with pytest.raises(RuntimeError, match="PORTAL_TOKEN_DAYS"):
        Settings.from_env()


def test_env_example_copied_with_blanks_loads(monkeypatch):
    """The blank-lines .env.example, loaded exactly as run_live_tests does, must give valid settings."""
    import os
    from pathlib import Path

    import run_live_tests
    from app.agents import get_engine

    monkeypatch.setattr(os, "environ", {})  # isolated copy, restored after the test: nothing leaks
    run_live_tests.load(Path(run_live_tests.__file__).resolve().parent / ".env.example")
    assert os.environ["RATE_LIMIT_PER_MINUTE"] == ""  # the example really has a blank number
    os.environ.update(SUPABASE_URL="https://p.supabase.test", SUPABASE_PUBLISHABLE_KEY="fake-pub",
                      SUPABASE_SECRET_KEY="fake-sec", PORTAL_BASE_URL="https://portal.test")
    s = Settings.from_env()
    assert (s.rate_limit_per_minute, s.portal_token_days, s.ai_engine) == (120, 30, "mock")
    assert get_engine(s.ai_engine).name == "mock"
