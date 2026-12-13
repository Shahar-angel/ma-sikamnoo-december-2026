"""Grok review of 13.12, batch 1 (backend): spoken digits, last value wins, the profile's VAT and diagnosis switches on the server, the Israel zone, rules notice on every task."""
import asyncio
from datetime import datetime, timedelta, timezone

import pytest

from app.agents import hebrew as H
from app.agents import opening as O
from app.agents.openai_engine import OpenAIEngine
from app.services import ai_voice
from tests.conftest import A, hdr
from tests.helpers import API, open_wo, post

NOW = datetime(2026, 12, 2, 8, 0, tzinfo=timezone.utc)


def spoken(*words):
    return H.phone_from_speech(H.tokens(" ".join(words)))


# ---- G-29: every number word a person says for a digit ----
@pytest.mark.parametrize("word,digit", [("אפס", 0), ("אחד", 1), ("אחת", 1), ("שתיים", 2), ("שתים", 2), ("שניים", 2), ("שנים", 2), ("שלוש", 3), ("שלושה", 3),
                                        ("ארבע", 4), ("ארבעה", 4), ("חמש", 5), ("חמישה", 5), ("שש", 6), ("שישה", 6), ("שבע", 7), ("שבעה", 7), ("שמונה", 8), ("תשע", 9), ("תשעה", 9)])
def test_every_digit_word_is_a_digit_in_a_spoken_phone(word, digit):
    assert spoken("אפס חמש אפס", word, "אחד אחד אחד אחד אחד אחד") == f"050-{digit}111111"


def test_a_phone_said_with_masculine_and_alternative_forms():
    assert spoken("אפס חמש שתים שלושה ארבעה חמישה שישה שבעה שמונה תשעה") == "052-3456789"


# ---- G-06: the LAST value wins after a self-correction ----
def test_last_phone_wins():
    assert spoken("0501234567 לא רגע 0521234567") == "052-1234567"
    assert spoken("אפס חמש אפס אחד שתיים שלוש ארבע חמש שש שבע, סליחה, 054 7654321") == "054-7654321"


def test_last_amount_wins_in_the_field_text_route(client):
    for said, want in (("מאה, לא רגע, מאה וחמישים", "150"), ("100 לא רגע 120", "120"), ("מאה וחמישים", "150")):
        assert post(client, "/ai/field-text", {"kind": "amount", "text": said}).json()["value"] == want
    assert post(client, "/ai/field-text", {"kind": "phone", "text": "0501234567 לא רגע 0521234567"}).json()["value"] == "052-1234567"


def test_the_rules_title_has_no_correction_marker():
    r = O.parse("לא רגע נזילה בברז", NOW)
    assert r["title"] == "נזילה בברז"
    assert O.parse("דנה, סליחה, נזילה בברז", NOW)["title"] == "נזילה בברז"
    assert O.parse("הברז לא עובד", NOW)["title"] == "הברז לא עובד"  # a real "לא" stays


# ---- G-05 + G-10: the professional's switches are enforced by the server ----
def put_profile(client, **over):
    r = client.put(f"{API}/profile", json={"full_name": "דני לוי", **over}, headers=hdr(A))
    assert r.status_code == 200, r.text


def propose(client, text):
    r = post(client, "/ai/propose-work-order", {"text": text})
    assert r.status_code == 201, r.text
    return r.json()


TEXT = "דנה, נזילה, ברז 200 עבודה 100"


def test_exempt_profile_gets_no_vat_unless_the_text_says_it(client):
    put_profile(client, vat_mode="exempt")
    t = propose(client, TEXT)
    assert t["result"]["data"]["add_vat"] is False and t["result"]["data"]["add_vat_source"] == "ai_inference"
    pre = post(client, f"/ai/tasks/{t['id']}/confirm").json()["prefill"]
    assert pre["add_vat"] is False and pre["add_vat_source"] == "ai_inference"  # the source survives to the next screen
    said = propose(client, TEXT + ' ועוד מע"מ')["result"]["data"]
    assert said["add_vat"] is True and said["add_vat_source"] == "original"
    assert propose(client, TEXT + ' בלי מע"מ')["result"]["data"]["add_vat"] is False


def test_add_profile_keeps_the_default_and_marks_it_unsaid(client):
    put_profile(client, vat_mode="add")
    d = propose(client, TEXT)["result"]["data"]
    assert d["add_vat"] is True and d["add_vat_source"] == "ai_inference"


def future():
    return (datetime.now(timezone.utc) + timedelta(days=3)).strftime("%Y-%m-%dT%H:%M:00Z")


def test_diagnosis_switch_off_is_enforced_on_the_server(client):
    put_profile(client, diagnosis_enabled=False)
    w = open_wo(client)
    r = post(client, f"/work-orders/{w['id']}/appointments", {"kind": "diagnosis", "starts_at": future()})
    assert r.status_code == 422 and r.json()["error"]["code"] == "diagnosis_disabled"
    assert post(client, f"/work-orders/{w['id']}/appointments", {"kind": "work", "starts_at": future()}).status_code == 201
    put_profile(client, diagnosis_enabled=True)
    assert post(client, f"/work-orders/{w['id']}/appointments", {"kind": "diagnosis", "starts_at": future()}).status_code == 201


def test_no_profile_row_means_diagnosis_is_allowed(client):
    w = open_wo(client)
    assert post(client, f"/work-orders/{w['id']}/appointments", {"kind": "diagnosis", "starts_at": future()}).status_code == 201


def test_ai_does_not_propose_a_diagnosis_when_it_is_off(client, monkeypatch):
    at = datetime(2026, 12, 3, 8, 0, tzinfo=timezone.utc)
    monkeypatch.setattr(ai_voice, "now", lambda: NOW)
    text = "דנה כהן, נזילה בברז, נקבע אבחון ל-3 בדצמבר בשעה 10"
    assert propose(client, text)["result"]["data"]["diagnosis"] is not None  # on (default): proposed
    put_profile(client, diagnosis_enabled=False)
    d = propose(client, text)["result"]["data"]
    assert d["diagnosis"] is None and d["visit_kind"] != "diagnosis"
    t = post(client, "/ai/propose-visit", {"text": "קבע אבחון לדנה ביום חמישי בעשר"}).json()
    assert t["status"] == "needs_clarification" and "כבויים" in t["result"]["question"], (t, at)


# ---- G-32: one Israel time helper ----
def test_israel_time_both_clock_changes():
    assert H.to_local(datetime(2026, 7, 1, 9, tzinfo=timezone.utc)).hour == 12 and H.to_local(datetime(2026, 12, 1, 9, tzinfo=timezone.utc)).hour == 11
    assert H.from_local(datetime(2026, 3, 27, 2, 30)) is None  # the hour that does not exist
    assert H.from_local(datetime(2026, 3, 27, 3, 30)) == datetime(2026, 3, 27, 0, 30, tzinfo=timezone.utc)
    assert H.from_local(datetime(2026, 10, 25, 1, 30)) == datetime(2026, 10, 24, 22, 30, tzinfo=timezone.utc)  # the repeated hour: the first one
    assert H.from_local(datetime(2026, 10, 25, 2, 30)) == datetime(2026, 10, 25, 0, 30, tzinfo=timezone.utc)


# ---- G-30: the rules answered ANY task: the envelope says so ----
@pytest.mark.parametrize("task,text", [("estimate", "ברז 200 עבודה 100"), ("visit", "קבע אבחון לאלדד ביום שלישי בעשר"), ("lookup", "מה קורה אצל דנה"),
                                       ("change", "תוספת אטם 30"), ("reschedule", "אני מאחר ברבע שעה"), ("completion", "החלפתי ברז"), ("propose_work_order", TEXT)])
def test_no_key_marks_every_task_as_rules(task, text):
    r = asyncio.run(OpenAIEngine(api_key="").run(task, {"text": text, "now": NOW}))
    assert r["engine"] == "rules"


# ---- G-20: the portal says until when the link is valid ----
def test_portal_view_carries_the_link_expiry(client):
    from tests.helpers import link, view
    w = open_wo(client)
    v = view(client, link(client, w))
    assert datetime.fromisoformat(v["expires_at"]) > datetime.now(timezone.utc) + timedelta(days=1)


# ---- G-13: an upload is internal unless the professional chooses to show it ----
def test_upload_is_internal_by_default_and_shown_only_on_request(client, fake):
    from tests.helpers import link, ptok, view
    from tests.test_records import up
    w = open_wo(client)
    hidden, shown = up(client, w).json(), up(client, w, show_to_customer="true").json()
    assert hidden["event_id"] != shown["event_id"]
    ev = {e["id"]: e for e in fake.tables["work_events"]}
    assert ev[hidden["event_id"]]["visibility"] == "internal" and ev[shown["event_id"]]["visibility"] == "customer"
    tok = link(client, w)
    assert [f["id"] for f in view(client, tok)["attachments"]] == [shown["id"]]
    assert client.get(f"{API}/portal/attachments/{hidden['id']}/url", headers=ptok(tok)).status_code == 404
    assert client.get(f"{API}/portal/attachments/{shown['id']}/url", headers=ptok(tok)).status_code == 200
    assert client.get(f"{API}/attachments/{hidden['id']}/url", headers=hdr(A)).status_code == 200  # the professional still sees it


# ---- G-32b: VAT per rate on the bill ----
def test_bill_lists_vat_once_per_rate():
    from app.services import bill
    agr = {"status": "approved", "items": [{"kind": "labor", "description": "עבודה", "amount": "100.00"}], "add_vat": True, "vat_rate": "18.00", "vat_amount": "18.00",
           "total_amount": "118.00", "terms": "x", "subtotal": "100.00"}
    ch = lambda rate, vat, st="approved": {"status": st, "items": None, "description": "תוספת", "additional_amount": "117.00", "subtotal": "100.00", "add_vat": True, "vat_rate": rate,
                                         "vat_amount": vat, "updated_at": "2026-12-13T08:00:00+00:00"}
    out = bill.build([agr], [ch("17.00", "17.00"), ch("17.00", "17.00"), ch("17.00", "17.00", "rejected")], [], [])
    assert out["vat_by_rate"] == [{"rate": "17.00", "amount": "34.00"}, {"rate": "18.00", "amount": "18.00"}] and out["vat_total"] == "52.00"
    assert bill.build([agr], [], [], [])["vat_by_rate"] == [{"rate": "18.00", "amount": "18.00"}]
    assert bill.build([], [], [], [])["vat_by_rate"] == []
