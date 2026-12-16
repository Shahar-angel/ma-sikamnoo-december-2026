"""Screens round 3: what the customer's portal shows, the visit-note chain, the estimate and addition flow, rescheduling, a duplicate phone,
and the home questions in general phrasing (the rules and a fake model; no network, no key)."""
import asyncio
import json
from datetime import datetime, timedelta, timezone

import pytest

from app.agents.mock import MockEngine
from app.agents.openai_engine import OpenAIEngine
from app.schemas.ai import EstimateData, LookupData
from app.services import ai_voice
from tests.conftest import A, hdr
from tests.helpers import API, decide, link, open_wo, post, ptok, view
from tests.test_api import mk_customer, mk_wo
from tests.test_openai import Fake

NOW = datetime(2026, 12, 7, 8, 0, tzinfo=timezone.utc)  # Monday 10:00 in Israel
SECRET = "הערה פנימית: לא לשכוח מברגה"


@pytest.fixture
def fixed(monkeypatch):
    monkeypatch.setattr(ai_voice, "now", lambda: NOW)


def estimate_task(client, w, text="חלק מאה, עבודה מאתיים, חריגה עד מאה, ועוד מע\"מ, עכשיו"):
    t = post(client, f"/work-orders/{w['id']}/ai/estimate", {"text": text}).json()
    assert t["status"] == "completed", t
    return t, post(client, f"/ai/tasks/{t['id']}/confirm").json()["prefill"]


def send_estimate(client, w):
    t, pre = estimate_task(client, w)
    ag = post(client, f"/work-orders/{w['id']}/agreements", pre).json()
    return post(client, f"/agreements/{ag['id']}/submit", {"version": ag["version"]}).json()


# ---- 1. the portal shows everything agreed, and nothing internal ----
def test_portal_shows_the_estimate_and_hides_the_internal_note(client, fake):
    w = open_wo(client, description="נזילה. " + SECRET + ", מאה ועוד מאתיים")
    post(client, f"/work-orders/{w['id']}/events", {"event_type": "system", "description": SECRET, "source_type": "original", "visibility": "internal"})
    post(client, f"/work-orders/{w['id']}/events", {"event_type": "work_progress", "description": "בדקתי את הצנרת", "source_type": "original", "visibility": "customer", "source_reference": "visit:x"})
    ag = send_estimate(client, w)
    tok = link(client, w)
    v = view(client, tok)
    est = v["agreements"][0]
    assert [i["amount"] for i in est["items"]] == ["100.00", "200.00"] and est["add_vat"] is True and est["vat_amount"] == "54.00"
    assert est["total_amount"] == "354.00" and est["overrun_cap"] == "100.00" and est["is_estimate"] and est["awaiting_decision"]
    assert {"business_name", "full_name", "phone", "website", "a11y_contact_name", "a11y_contact_phone", "a11y_contact_email"} == set(v["professional"]) and v["work_order"]["title"] and "description" not in v["work_order"]
    blob = json.dumps(v, ensure_ascii=False)
    assert "סודית" not in blob and "מברגה" not in blob and SECRET not in blob and "בדקתי את הצנרת" in blob
    # the approval is bound to the version and the view that were shown
    assert decide(client, tok, "agreement", {**est, "view_hash": "0" * 64}).status_code == 409
    assert decide(client, tok, "agreement", {**est, "version": est["version"] + 1}).status_code == 409
    assert decide(client, tok, "agreement", est).status_code == 200
    after = view(client, tok)
    assert after["agreements"][0]["status"] == "approved" and after["overrun"]["maximum"] == "100.00" and after["bill"]["total"] == "354.00"
    assert ag["status"] == "pending"


def test_expired_link_is_one_clear_404(client, fake):
    w = open_wo(client)
    tok = link(client, w)
    fake.tables["portal_tokens"][-1]["expires_at"] = (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat()
    r = client.get(f"{API}/portal", headers=ptok(tok))
    assert r.status_code == 404 and r.json()["error"]["code"] == "not_found"


# ---- 2. visit notes: internal by default, customer-visible when ticked ----
# ---- 3. the estimate and the addition ----
# ---- 4. reschedule to any time ----
# ---- 5. the same phone, another customer: the database and the API allow it ----
def test_two_customers_may_share_a_phone(client):
    a, b = mk_customer(client, full_name="משפחת כהן אמא"), mk_customer(client, full_name="משפחת כהן בן")
    assert a["phone"] == b["phone"] and a["id"] != b["id"]
    hits = client.get(f"{API}/customers", params={"q": a["phone"]}, headers=hdr()).json()["items"]
    assert {h["id"] for h in hits} == {a["id"], b["id"]}


# ---- 6. the home questions in general phrasing ----
PHRASES = [("אמנון לחמי", "אמנון לחמי"), ("מה עם אמנון?", "אמנון"), ("תביא לי את הלקוח לחמי", "לחמי"), ("מה קורה אצל אמנון לחמי", "אמנון לחמי"),
           ("הלקוח מהגפן 5", "מהגפן 5"), ("0501234567", "0501234567")]


@pytest.mark.parametrize("text,query", PHRASES)
def test_rules_catch_general_phrasing(text, query):
    r = asyncio.run(MockEngine().run("lookup", {"text": text, "now": NOW}))
    assert r["data"]["query"] == query and r["data"]["intent"] == "status", r


@pytest.mark.parametrize("text,query", PHRASES)
def test_fake_model_answers_are_validated(text, query):
    f = Fake({"intent": "status", "customer_query": query.replace("מהגפן", "הגפן"), "period_text": None})
    r = asyncio.run(OpenAIEngine(client=f).run("lookup", {"text": text, "now": NOW}))
    d = LookupData.model_validate({**r["data"], "candidates": []})
    assert r["engine"] == "openai" and d.query == query.replace("מהגפן", "הגפן") and f.calls[0]["text"]["format"]["name"] == "lookup"


def test_model_period_and_bad_output_fall_back_to_the_rules():
    f = Fake({"intent": "period_sum", "customer_query": "אמנון", "period_text": "השנה"})
    d = asyncio.run(OpenAIEngine(client=f).run("lookup", {"text": "כמה גביתי מאמנון השנה", "now": NOW}))["data"]
    assert d["intent"] == "period_sum" and d["period"]["from"] == "2025-12-31T22:00:00Z"
    d = asyncio.run(OpenAIEngine(client=Fake({"intent": "period_sum", "customer_query": "אמנון", "period_text": "בלה"})).run("lookup", {"text": "כמה גביתי מאמנון", "now": NOW}))
    assert d["data"] == {} and "תקופה" in d["question"]  # the period is parsed by the rules: a made-up phrase is a question
    r = asyncio.run(OpenAIEngine(client=Fake("not json")).run("lookup", {"text": "מה קורה אצל אמנון לחמי", "now": NOW}))
    assert r["engine"] == "rules" and r["data"]["query"] == "אמנון לחמי"


def test_fake_model_estimate_is_validated_and_messy_input_falls_back():
    raw = {"items": [{"kind": "part", "description": "חלק", "amount": "100"}, {"kind": "labor", "description": "עבודה", "amount": "200"}], "vat": "plus_vat",
           "overrun_cap": "100", "finding": None, "when_kind": "now", "when_local_datetime": None, "unsure": []}
    f = Fake(raw)
    r = asyncio.run(OpenAIEngine(client=f).run("estimate", {"text": "חלק מאה עבודה מאתיים חריגה עד מאה", "now": NOW}))
    d = EstimateData.model_validate(r["data"])
    assert r["engine"] == "openai" and [i.amount for i in d.items] == ["100.00", "200.00"] and d.overrun_cap == "100.00" and d.add_vat and d.when.mode == "now"
    assert f.calls[0]["text"]["format"]["name"] == "estimate"
    unknown = asyncio.run(OpenAIEngine(client=Fake({**raw, "items": [{"kind": "part", "description": "חלק", "amount": None}]})).run("estimate", {"text": "חלק לא ידוע, עכשיו", "now": NOW}))
    assert [i["amount"] for i in unknown["data"]["items"]] == [None]
    bad = asyncio.run(OpenAIEngine(client=Fake({**raw, "items": [{"kind": "part", "description": "חלק", "amount": "הרבה"}]})).run("estimate", {"text": "חלק מאה, עכשיו", "now": NOW}))
    assert bad["engine"] == "rules"  # an amount the server cannot read: the rules answer instead


# the search: tolerant of word order, prefixes and filler; the choice list for several; a clear "not found"
def people(client):
    for n, p, a in (("אמנון לחמי", "050-111-2222", "הגפן 5, רעננה"), ("אמנון כהן", "052-333-4444", "הרצל 1, חיפה"), ("דנה לחמי", "054-555-6666", "הנשיא 3, חולון")):
        mk_customer(client, full_name=n, phone=p, address=a)


def lookup(client, text):
    return post(client, "/ai/lookup", {"text": text}).json()


@pytest.mark.parametrize("text,names", [
    ("אמנון לחמי", {"אמנון לחמי"}), ("לחמי אמנון", {"אמנון לחמי"}), ("מה קורה אצל אמנון לחמי", {"אמנון לחמי"}), ("תביא לי את הלקוח לחמי", {"אמנון לחמי", "דנה לחמי"}),
    ("הלקוח מהגפן 5", {"אמנון לחמי"}), ("מה עם אמנון?", {"אמנון לחמי", "אמנון כהן"}), ("0501112222", {"אמנון לחמי"}), ("הלקוח הלחמי", {"אמנון לחמי", "דנה לחמי"})])
def test_tolerant_customer_search_through_lookup(client, fixed, text, names):
    people(client)
    t = lookup(client, text)
    assert t["status"] == "completed", t
    assert {c["full_name"] for c in t["result"]["data"]["candidates"]} == names
    assert (t["result"]["data"]["question"] is not None) == (len(names) > 1)  # several: a short choice list


def test_nobody_found_says_so_with_the_name(client, fixed):
    people(client)
    t = lookup(client, "מה קורה אצל יוסף פלוני")
    assert t["status"] == "needs_clarification" and t["result"]["question"] == "לא מצאתי לקוח בשם יוסף פלוני"


def test_customers_search_route_is_tolerant_too(client):
    people(client)
    names = lambda q: {h["full_name"] for h in client.get(f"{API}/customers", params={"q": q}, headers=hdr()).json()["items"]}
    assert names("לחמי אמנון") == {"אמנון לחמי"} and names("הגפן") == {"אמנון לחמי"} and names("xx לחמי") == {"אמנון לחמי", "דנה לחמי"}
