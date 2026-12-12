"""Stage-flow round: the diagnosis switch in the profile (API and voice), the diagnosis-fee root cause (a price of a line is never the visit's fee),
and the portal showing the visit fee before the customer answers."""
import asyncio
from datetime import datetime, timezone

from app.agents.mock import MockEngine
from app.agents.openai_engine import OpenAIEngine
from tests.conftest import A, hdr
from tests.helpers import API
from tests.test_openai import Fake
from tests.test_wrap_vat import put_profile

NOW = datetime(2026, 12, 11, 7, 0, tzinfo=timezone.utc)
# the owner's real sentence (11.12): two priced lines and "a diagnosis visit is needed"; NO price was said for the visit
OWNER_FEE = "אדיר רשתי, עבודה על מערכת לקוחות 100 שקל, תיקון עיפרון 50 שקל, טלפון 054-568-1871, נדרש ביקור אבחון"
BLANK = {"customer_name": None, "customer_phone": None, "address": None, "title": None, "items": [], "vat": "not_said", "visit_kind": None,
         "visit_local_datetime": None, "diagnosis_fee": None, "internal_note": None, "unsure": []}


def model(raw, text):
    return asyncio.run(OpenAIEngine(client=Fake({**BLANK, **raw})).run("propose_work_order", {"text": text, "now": NOW}))["data"]


# ---- the profile switch ----
def test_diagnosis_enabled_defaults_on_and_voice_put_keeps_it(client):
    assert client.get(f"{API}/profile", headers=hdr(A)).json()["diagnosis_enabled"] is True
    assert put_profile(client, diagnosis_enabled=False).json()["diagnosis_enabled"] is False
    assert put_profile(client).json()["diagnosis_enabled"] is False  # not sent: unchanged
    assert put_profile(client, diagnosis_enabled="maybe").status_code == 422
    assert put_profile(client, diagnosis_enabled=True).json()["diagnosis_enabled"] is True


def test_voice_profile_says_the_switch():
    e = MockEngine()
    r = asyncio.run(e.run("profile", {"text": "קוראים לי יוסי כהן, אינסטלציה כהן, 050-1234567, אני לא עושה ביקורי אבחון"}))["data"]
    assert r["diagnosis_enabled"] is False and r["full_name"]["value"] == "יוסי כהן" and r["business_name"]["value"] == "אינסטלציה כהן"
    r = asyncio.run(e.run("profile", {"text": "אני עושה ביקורי אבחון"}))["data"]
    assert r["diagnosis_enabled"] is True and r["business_name"]["value"] is None  # the switch sentence is never a business name
    r = asyncio.run(e.run("profile", {"text": "קוראים לי יוסי כהן"}))["data"]
    assert r["diagnosis_enabled"] is None


def test_voice_profile_confirm_prefill_carries_the_switch(client):
    from tests.helpers import post
    client.put(f"{API}/profile", json={"full_name": "דני לוי"}, headers=hdr(A))
    t = client.post(f"{API}/ai/propose-profile", json={"text": "אני לא עושה ביקורי אבחון"}, headers=hdr(A))
    assert t.status_code == 201, t.text
    c = client.post(f"{API}/ai/tasks/{t.json()['id']}/confirm", headers=hdr(A))
    assert c.status_code == 200 and c.json()["prefill"] == {"diagnosis_enabled": False}


# ---- item 4 (b): the fee that was never said ----
def test_rules_never_make_a_fee_from_a_priced_line():
    d = asyncio.run(MockEngine().run("propose_work_order", {"text": OWNER_FEE, "now": NOW}))["data"]
    assert (d["diagnosis"] or {}).get("net_amount") is None and sorted(i["amount"] for i in d["items"]) == ["100.00", "50.00"]


def test_model_fee_equal_to_a_line_is_dropped_and_asked():
    raw = {"customer_name": "אדיר רשתי", "title": "עבודה על מערכת לקוחות", "items": [{"kind": "labor", "description": "עבודה על מערכת לקוחות", "amount": "100"}, {"kind": "part", "description": "תיקון עיפרון", "amount": "50"}],
           "visit_kind": "diagnosis", "visit_local_datetime": "2026-12-13T11:00", "diagnosis_fee": "100"}  # the model reused the first line's price
    d = model(raw, OWNER_FEE)
    assert d["diagnosis"]["net_amount"] is None and d["question"]


def test_model_fee_said_for_the_visit_is_kept():
    text = "דנה כהן, נזילה, אבחון מחר בעשר, עלות האבחון 150 שקל"
    d = model({"customer_name": "דנה כהן", "title": "נזילה", "visit_kind": "diagnosis", "visit_local_datetime": "2026-12-12T10:00", "diagnosis_fee": "150"}, text)
    assert d["diagnosis"]["net_amount"] == "150.00"
    d = model({"customer_name": "דנה", "items": [{"kind": "part", "description": "ברז", "amount": "150"}], "visit_kind": "diagnosis", "visit_local_datetime": "2026-12-12T10:00", "diagnosis_fee": "150"},
              "דנה, ברז 150, אבחון מחר בעשר, האבחון 150")
    assert d["diagnosis"]["net_amount"] == "150.00"  # said twice: once for the line, once for the visit


def test_prompt_forbids_a_line_price_as_the_fee():
    from app.agents.extract import SYSTEM
    assert "NEVER the diagnosis fee" in SYSTEM


# ---- item 4 (a): the fee on the customer's page, before the visit is confirmed ----
def test_portal_appointment_carries_the_fee_while_proposed(client):
    from datetime import timedelta
    from tests.appointment_flow import z
    from tests.helpers import link, open_wo, post, view
    from tests.test_appointments import at
    w = open_wo(client)
    a = post(client, f"/work-orders/{w['id']}/appointments", {"kind": "diagnosis", "starts_at": z(at()), "net_amount": "100.00", "add_vat": True})
    assert a.status_code == 201, a.text
    ap = view(client, link(client, w))["appointments"][0]
    assert ap["status"] == "proposed" and ap["fee"]["total"] == "118.00" and ap["fee"]["net_amount"] == "100.00"


def test_spoken_email_and_field_text_kind():
    from app.api.ai import spoken_email
    assert spoken_email("דנה שטרודל גימייל נקודה קום") == "דנה@gmail.com"
    assert spoken_email("dana at") == "dana at"
    assert spoken_email("a שטרודל b נקודה co נקודה il") == "a@b.co.il"
