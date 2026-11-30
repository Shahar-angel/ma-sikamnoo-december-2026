"""Offline tests for the live-test user helper (no network, no LIVE_SUPABASE)."""
import httpx
import pytest

from tests.live.auth_users import create_user

URL, PUB, SEC = "https://x.supabase.test", "sb_publishable_PUBKEY123", "sb_secret_SECRETKEY456"


def make(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def run(handler):
    with make(handler) as c:
        return create_user(c, URL, PUB, SEC)


def ok_handler(req):
    if req.url.path == "/auth/v1/admin/users":
        assert req.headers["apikey"] == SEC and "authorization" not in req.headers
        import json
        j = json.loads(req.content)
        assert j["email_confirm"] is True and j["email"].endswith("@example.test") and j["password"]
        return httpx.Response(200, json={"id": "u"})
    assert req.url.path == "/auth/v1/token" and req.url.params["grant_type"] == "password"
    assert req.headers["apikey"] == PUB and "authorization" not in req.headers
    return httpx.Response(200, json={"access_token": "tok-123"})


def test_success_returns_bearer_header():
    assert run(ok_handler) == {"Authorization": "Bearer tok-123"}


def fail_message(handler):
    with pytest.raises(pytest.fail.Exception) as e:
        run(handler)
    return e.value.msg


def test_400_with_error_code_reports_step_status_code():
    m = fail_message(lambda r: httpx.Response(400, json={"error_code": "email_address_invalid", "msg": "bad foo@x.test"}))
    assert "create user" in m and "400" in m and "email_address_invalid" in m and "foo@x.test" not in m


def test_login_failure_is_failure_with_step():
    def h(req):
        return httpx.Response(200, json={"id": "u"}) if "admin" in req.url.path else httpx.Response(400, json={"error_code": "invalid_credentials"})
    m = fail_message(h)
    assert "login" in m and "400" in m and "invalid_credentials" in m


@pytest.mark.parametrize("code", ["<script>alert(1)</script>", "A" * 200, "a" * 61, "has space", 123, None, ["x"]])
def test_malicious_or_long_error_code_becomes_unknown(code):
    m = fail_message(lambda r: httpx.Response(422, json={"error_code": code}))
    assert "unknown" in m and "script" not in m and "AAAA" not in m


@pytest.mark.parametrize("body", [b"<html>secret</html>", b"", b"[1,2]", b'"str"'])
def test_non_json_or_odd_body(body):
    m = fail_message(lambda r: httpx.Response(500, content=body))
    assert "500" in m and "unknown" in m and "secret" not in m


def test_network_error_reports_class_name_only_and_hides_cause():
    def boom(req):
        raise httpx.ConnectError(f"cannot reach {req.url} key={SEC}")
    with pytest.raises(pytest.fail.Exception) as e:
        run(boom)
    assert "ConnectError" in e.value.msg and SEC not in e.value.msg and "cannot reach" not in e.value.msg
    assert e.value.__cause__ is None and e.value.__suppress_context__


def test_no_secret_email_or_password_in_any_failure_message():
    seen = {}

    def h(req):
        import json
        if req.content:
            seen.update(json.loads(req.content))
        return httpx.Response(400, json={"error_code": "weak_password", "msg": f"{SEC} {PUB}"})
    m = fail_message(h)
    for s in (SEC, PUB, seen["email"], seen["password"]):
        assert s not in m
