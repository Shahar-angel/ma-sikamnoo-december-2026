"""Fixes to round 1: F1 unhandled errors, F2 start command, F3 control characters in email, N1 JWKS refresh."""
import asyncio
import logging
import pathlib

import pytest
from fastapi.testclient import TestClient

from app.core import auth
from app.core.middleware import Guard
from app.main import create_app
from tests.conftest import KEY, KID, A, hdr, jwk, settings
from tests.test_api import CUST
from tests.test_auth import P, err


def test_unhandled_error_is_not_reraised_and_logs_type_and_path_only(fake, caplog, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("tok=SECRET-TOKEN customer=דנה-כהן")
    monkeypatch.setattr("app.api.customers.CustomerOut.model_validate", boom)
    caplog.set_level(logging.DEBUG)
    c = TestClient(create_app(settings(), fake.transport()), raise_server_exceptions=True)  # would raise if re-raised
    with c:
        assert c.post("/api/v1/customers", json=CUST, headers=hdr()).status_code == 201
        r = c.get("/api/v1/customers", headers=hdr())
    err(r, 500, "internal_error")
    assert all(rec.exc_info is None for rec in caplog.records)  # no traceback attached
    assert "SECRET-TOKEN" not in caplog.text and "RuntimeError on GET /api/v1/customers" in caplog.text


def test_500_carries_cors_headers(fake, monkeypatch):
    monkeypatch.setattr("app.api.customers.CustomerOut.model_validate", lambda *a, **k: 1 / 0)
    c = TestClient(create_app(settings(), fake.transport()), raise_server_exceptions=False)
    with c:
        monkeypatch.undo()
        c.post("/api/v1/customers", json=CUST, headers=hdr())
        monkeypatch.setattr("app.api.customers.CustomerOut.model_validate", lambda *a, **k: 1 / 0)
        r = c.get("/api/v1/customers", headers={**hdr(), "Origin": "https://app.example.test"})
    assert r.status_code == 500 and r.headers["access-control-allow-origin"] == "https://app.example.test"


def run_asgi(app, path="/x"):
    sent = []

    async def go():
        async def recv():
            return {"type": "http.request", "body": b"", "more_body": False}

        async def send(m):
            sent.append(m)

        await Guard(app)({"type": "http", "method": "GET", "path": path, "headers": []}, recv, send)

    asyncio.run(go())
    return sent


def test_guard_after_response_started_closes_without_logging_values(caplog):
    async def app(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"part", "more_body": True})
        raise ValueError("SECRET-VALUE")
    caplog.set_level(logging.DEBUG)
    sent = run_asgi(app)
    assert sent[-1] == {"type": "http.response.body", "body": b"", "more_body": False}
    assert "SECRET-VALUE" not in caplog.text and "ValueError on GET /x" in caplog.text


def test_guard_swallows_error_even_when_close_fails():
    async def app(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"done"})
        raise ValueError("x")
    run_asgi(app)  # no exception


def test_deployment_start_command():
    text = (pathlib.Path(__file__).parents[2] / "docs" / "DEPLOYMENT.md").read_text(encoding="utf-8")
    assert "python serve.py" in text and "$PORT" in text  # one service, started by serve.py (the Dockerfile CMD)
    assert "app.main:app" not in text


@pytest.mark.parametrize("email", ["a\x00@b.com", "a@b.com\x00", "a@b\x01.com", "a@\x7fb.com", "a@b.c\x1fom", "a\x1f@b.com"])
def test_email_rejects_control_characters(client, email):
    err(client.post("/api/v1/customers", json={**CUST, "email": email}, headers=hdr()), 422, "validation_error")


def test_email_normal_still_ok(client):
    assert client.post("/api/v1/customers", json={**CUST, "email": "דנה@example.com"}, headers=hdr()).status_code == 201


def jwks(client):
    return client.app.state.jwks


def test_jwks_refreshes_after_ten_minutes_and_drops_stale_keys(client, fake):
    assert client.get(P, headers=hdr()).status_code == 200 and fake.jwks_calls == 1
    jwks(client).fetched -= auth.JWKS_MAX_AGE + 1
    jwks(client).attempted -= 61
    fake.jwks_keys = [jwk(KEY, "kid-2")]  # kid-1 was rotated out
    assert client.get(P, headers=hdr(kid="kid-2")).status_code == 200
    assert fake.jwks_calls == 2
    err(client.get(P, headers=hdr()), 401, "unauthorized")  # the old key is gone, not merely shadowed


def test_jwks_not_refreshed_while_fresh(client, fake):
    client.get(P, headers=hdr())
    client.get(P, headers=hdr())
    assert fake.jwks_calls == 1


def test_jwks_refresh_failure_uses_stale_keys_only_within_grace(client, fake):
    client.get(P, headers=hdr())
    fake.fail = "jwks"
    jwks(client).fetched -= auth.JWKS_MAX_AGE + 1
    jwks(client).attempted -= 61
    assert client.get(P, headers=hdr()).status_code == 200  # stale but inside the grace window
    jwks(client).fetched -= auth.JWKS_GRACE + 1
    jwks(client).attempted -= 61
    err(client.get(P, headers=hdr()), 502, "upstream_error")  # past it: fail closed
    jwks(client).attempted -= 61
    err(client.get(P, headers=hdr()), 502, "upstream_error")
    fake.fail = None
    jwks(client).attempted -= 61
    assert client.get(P, headers=hdr()).status_code == 200  # recovers on the next successful refresh


def test_jwks_stale_and_attempt_interval_still_fails_closed(client, fake):
    client.get(P, headers=hdr())
    fake.fail = "jwks"
    jwks(client).fetched -= auth.JWKS_MAX_AGE + auth.JWKS_GRACE + 1  # refresh skipped by the interval
    err(client.get(P, headers=hdr()), 502, "upstream_error")


def test_cors_allows_portal_header_and_delete(client):
    r = client.options("/api/v1/portal", headers={"Origin": "https://app.example.test", "Access-Control-Request-Method": "DELETE",
                                                   "Access-Control-Request-Headers": "x-portal-token"})
    assert r.status_code == 200 and "DELETE" in r.headers["access-control-allow-methods"] and "X-Portal-Token" in r.headers["access-control-allow-headers"]
