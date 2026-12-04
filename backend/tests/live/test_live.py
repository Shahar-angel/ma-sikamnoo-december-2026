"""Opt-in live check against the DEV Supabase project. Skipped unless LIVE_SUPABASE=1 and the settings are in os.environ.
Run it with `python run_live_tests.py` (see the README): the runner loads the env file itself, so nobody has to display it.

Creates two throwaway users through the Auth admin API (random @example.test addresses, email_confirm true, so no email
is sent and public-signup email validation is bypassed), then signs them in with the password grant. Any non-success
status is a test FAILURE, never a skip. The test also refuses unless SUPABASE_URL is exactly the DEV project's host.
The rows it creates stay (history is append-only by design).
Nothing here prints keys, tokens, passwords, emails or response bodies: failures report a step, a status and an error_code."""
import os
from dataclasses import replace
import secrets
from urllib.parse import urlparse

import httpx
import pytest

NEEDED = ("SUPABASE_URL", "SUPABASE_PUBLISHABLE_KEY", "SUPABASE_SECRET_KEY", "PORTAL_BASE_URL")
if os.environ.get("LIVE_SUPABASE") != "1" or any(not os.environ.get(k) for k in NEEDED):
    pytest.skip("live tests are opt-in: set LIVE_SUPABASE=1 and the Supabase settings (use run_live_tests.py)", allow_module_level=True)

from fastapi.testclient import TestClient  # noqa: E402

from app.core.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402
from run_live_tests import DEV_REF  # noqa: E402
from tests.live.auth_users import create_user  # noqa: E402

API = "/api/v1"


@pytest.fixture(scope="module")
def app_client():
    # every story shares one client IP ("testclient"), so the per-IP limits (120 and 60 a minute) would trip on the suite itself;
    # the limiters are covered offline (test_auth, test_portal), so here they are only raised
    settings = replace(Settings.from_env(), rate_limit_per_minute=100_000, portal_rate_limit_per_minute=100_000)
    with TestClient(create_app(settings), raise_server_exceptions=False) as c:
        yield c


@pytest.fixture  # fresh users per test: the stories search by name ("דנה"), so earlier tests' customers must not be visible
def users(app_client):
    url = os.environ["SUPABASE_URL"].rstrip("/")
    if urlparse(url).hostname != f"{DEV_REF}.supabase.co":  # these tests write rows that cannot be deleted
        pytest.fail("refused: SUPABASE_URL is not the DEV project", pytrace=False)
    key, secret = os.environ["SUPABASE_PUBLISHABLE_KEY"], os.environ["SUPABASE_SECRET_KEY"]
    with httpx.Client(timeout=15) as c:
        pair = create_user(c, url, key, secret), create_user(c, url, key, secret)
    for headers, name in zip(pair, ("Live Test A", "Live Test B")):  # every story needs a profile before its first customer
        ok(app_client.put(f"{API}/profile", json={"full_name": name}, headers=headers), 200, "profile")
    return pair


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


def test_money_round_flow(app_client, users):
    """Round 1 (money) on its own work order, by the same two users. Needs VAT 18.00 on DEV (asserted first)."""
    from tests.money_flow import money_story
    a, b = users
    c = app_client
    cust = ok(c.post(f"{API}/customers", json={"full_name": "Live Money Customer", "phone": "050-000-0000", "address": "Test St 2"}, headers=a), 201, "money customer")
    w = ok(c.post(f"{API}/work-orders", json={"customer_id": cust["id"], "title": "Live money check"}, headers=a), 201, "money work order")["id"]
    ok(c.patch(f"{API}/work-orders/{w}", json={"status": "open"}, headers=a), 200, "money open")
    money_story(c, a, b, w, ok)


def test_appointment_round_flow(app_client, users):
    """Round 2 (appointments) on its own work order, by the same two users. Needs VAT 18.00 on DEV (asserted first)."""
    from tests.appointment_flow import appointment_story
    a, b = users
    c = app_client
    cust = ok(c.post(f"{API}/customers", json={"full_name": "Live Appointment Customer", "phone": "050-000-0000", "address": "Test St 3"}, headers=a), 201, "appointment customer")
    w = ok(c.post(f"{API}/work-orders", json={"customer_id": cust["id"], "title": "Live appointment check"}, headers=a), 201, "appointment work order")["id"]
    ok(c.patch(f"{API}/work-orders/{w}", json={"status": "open"}, headers=a), 200, "appointment open")
    appointment_story(c, a, b, w, ok)


def test_reminder_round_flow(app_client, users):
    """Round 3 (reminders) by the same two users: the prefs, the queue rows of a confirmed appointment, a reschedule that cancels the
    old ones, and one run of the SIMULATED sender. The run may also send other pending rows on DEV: it only simulates, and
    marks every row it touches as simulated. A real provider never runs here (MESSAGING is not read by this test)."""
    import asyncio

    from app.services.messaging import SimulatedSender
    from app.services.reminders import run_once
    from app.services.supabase import SupabaseFactory
    from tests.reminder_flow import reminder_story
    a, b = users
    c = app_client
    cust = ok(c.post(f"{API}/customers", json={"full_name": "Live Reminder Customer", "phone": "050-000-0000", "address": "Test St 4"}, headers=a), 201, "reminder customer")
    w = ok(c.post(f"{API}/work-orders", json={"customer_id": cust["id"], "title": "Live reminder check"}, headers=a), 201, "reminder work order")["id"]
    ok(c.patch(f"{API}/work-orders/{w}", json={"status": "open"}, headers=a), 200, "reminder open")
    settings = Settings.from_env()

    def send():
        async def go():
            async with httpx.AsyncClient(timeout=15) as http:
                return await run_once(SupabaseFactory(http, settings), SimulatedSender(), 50)
        return asyncio.run(go())

    reminder_story(c, a, b, w, ok, send)


def test_customer_round_flow(app_client, users):
    """Round 4b (customer search, the card, the itemised bill) by the same two users. Needs VAT 18.00 on DEV and the
    20261202120000 migration applied (the search function). Run only after that migration is applied."""
    from tests.customer_flow import customer_story
    a, b = users
    customer_story(app_client, a, b, ok, secrets.token_hex(4))


def test_voice_round_flow(app_client, users):
    """Round 5 (voice, simulated, the mock engine) by the same two users: the demo's sentences become proposals, every confirm returns
    a prefill, and the normal routes accept it unchanged. Needs VAT 18.00 on DEV. Creates its own customers named דנה."""
    from tests.voice_flow import voice_story
    a, b = users
    voice_story(app_client, a, b, ok)


def test_history_round_flow(app_client, users):
    """Round 4c (history and summaries on request) by the same two users: a spoken request, confirm, the prefilled GET. Needs VAT 18.00 on DEV.
    Writes one audit row per history view, as designed."""
    from tests.customer_flow import history_story
    a, b = users
    history_story(app_client, a, b, ok, secrets.token_hex(4))
