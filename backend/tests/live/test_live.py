"""Opt-in live check against a real Supabase project. Skipped unless LIVE_SUPABASE=1 and the settings are in os.environ.
Run it with `python run_live_tests.py` (see the README): the runner loads the env file itself, so nobody has to display it.

Creates two throwaway users through Auth signup (random @example.test addresses) and only when signup returns a session;
otherwise it skips (e.g. email confirmation is on). The rows it creates stay (history is append-only by design).
Nothing here prints keys, tokens, passwords or response bodies: failures report a step name and a status code only."""
import os
import secrets
import uuid

import httpx
import pytest

NEEDED = ("SUPABASE_URL", "SUPABASE_PUBLISHABLE_KEY", "SUPABASE_SECRET_KEY", "PORTAL_BASE_URL")
if os.environ.get("LIVE_SUPABASE") != "1" or any(not os.environ.get(k) for k in NEEDED):
    pytest.skip("live tests are opt-in: set LIVE_SUPABASE=1 and the Supabase settings (use run_live_tests.py)", allow_module_level=True)

from fastapi.testclient import TestClient  # noqa: E402

from app.core.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402

API = "/api/v1"


def signup() -> dict:
    url, key = os.environ["SUPABASE_URL"].rstrip("/"), os.environ["SUPABASE_PUBLISHABLE_KEY"]
    email, password = f"live-{uuid.uuid4().hex[:12]}@example.test", secrets.token_urlsafe(24)
    r = httpx.post(f"{url}/auth/v1/signup", json={"email": email, "password": password}, headers={"apikey": key}, timeout=15)
    token = r.json().get("access_token") if r.status_code == 200 else None
    if not token:
        pytest.skip(f"signup returned no session (status {r.status_code}): email confirmation is probably on; no live run possible")
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture(scope="module")
def app_client():
    with TestClient(create_app(Settings.from_env()), raise_server_exceptions=False) as c:
        yield c


@pytest.fixture(scope="module")
def users():
    return signup(), signup()


def ok(r, status, step):
    assert r.status_code == status, f"{step}: expected {status}, got {r.status_code}"  # never the body
    return r.json() if r.content else None


def test_core_flow_and_isolation(app_client, users):
    a, b = users
    c = app_client
    ok(c.put(f"{API}/profile", json={"full_name": "Live Test A"}, headers=a), 200, "profile a")
    ok(c.put(f"{API}/profile", json={"full_name": "Live Test B"}, headers=b), 200, "profile b")
    cust = ok(c.post(f"{API}/customers", json={"full_name": "Live Customer", "phone": "050-000-0000", "address": "Test St 1"}, headers=a), 201, "customer")
    wo = ok(c.post(f"{API}/work-orders", json={"customer_id": cust["id"], "title": "Live check"}, headers=a), 201, "work order")
    w = wo["id"]
    ok(c.patch(f"{API}/work-orders/{w}", json={"status": "open"}, headers=a), 200, "open")
    ok(c.post(f"{API}/work-orders/{w}/events", json={"event_type": "initial_diagnosis", "description": "live", "source_type": "original"}, headers=a), 201, "event")
    ag = ok(c.post(f"{API}/work-orders/{w}/agreements", json={"total_amount": "500.00", "terms": "live terms"}, headers=a), 201, "agreement")
    ok(c.post(f"{API}/agreements/{ag['id']}/submit", json={"version": ag["version"]}, headers=a), 200, "submit")

    # isolation: B sees and changes nothing of A
    for method, path in (("GET", f"/customers/{cust['id']}"), ("GET", f"/work-orders/{w}"), ("GET", f"/work-orders/{w}/events"),
                         ("GET", f"/work-orders/{w}/summary"), ("POST", f"/work-orders/{w}/portal-link"), ("POST", f"/work-orders/{w}/complete")):
        ok(c.request(method, API + path, headers=b), 404, f"isolation {method} {path.split('/')[1]}")
    ok(c.post(f"{API}/agreements/{ag['id']}/withdraw", headers=b), 404, "isolation withdraw")
    assert c.get(f"{API}/work-orders", headers=b).json()["items"] == []

    # the customer's side
    token = ok(c.post(f"{API}/work-orders/{w}/portal-link", headers=a), 201, "link")["url"].split("#", 1)[1]
    pt = {"X-Portal-Token": token}
    view = ok(c.get(f"{API}/portal", headers=pt), 200, "portal view")
    item = view["agreements"][0]
    body = {"type": "agreement", "id": item["id"], "version": item["version"], "decision": "approved", "view_hash": item["view_hash"]}
    ok(c.post(f"{API}/portal/decisions", json=body, headers=pt), 200, "decision")
    ok(c.post(f"{API}/portal/decisions", json=body, headers=pt), 409, "second decision")
    assert ok(c.get(f"{API}/work-orders/{w}/summary", headers=a), 200, "summary")["agreed_total"] == "500.00"
    assert ok(c.get(f"{API}/portal", headers=pt), 200, "portal after")["agreed_total"] == "500.00"
    ok(c.get(f"{API}/portal", headers={"X-Portal-Token": secrets.token_urlsafe(32)}), 404, "bad token")

    # finish
    ok(c.post(f"{API}/work-orders/{w}/complete", headers=a), 200, "complete")
    ok(c.post(f"{API}/work-orders/{w}/completion-summary", json={"text": "live summary"}, headers=a), 201, "summary text")
    note = ok(c.post(f"{API}/work-orders/{w}/notifications", json={"type": "completion"}, headers=a), 201, "notification")
    assert note["status"] == "manual_copy"
    ok(c.post(f"{API}/work-orders/{w}/ai/analyze", headers=a), 201, "ai analyze")
