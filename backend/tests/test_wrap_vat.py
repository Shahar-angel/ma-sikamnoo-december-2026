"""Round 5: a phone said in free text is never lost, the profile's VAT mode, and the professional's details around customer messages. Made-up data only."""
from datetime import datetime, timezone

import pytest

from app.agents import extract as X
from app.agents import opening as O
from app.services.reminders import build_text
from app.services.wrap import wrap
from tests.conftest import A, hdr
from tests.helpers import API, open_wo, post

NOW = datetime(2026, 12, 5, 10, 30, tzinfo=timezone.utc)
BASE = "דויד מנחם רוצים סידור פנלים ועוד צבע גר ברחוב היקינטון 7 תל אביב "
SPOKEN = "סלולרי אפס חמש ארבע אחד שתיים שלוש ארבע חמש שש שבע"


@pytest.mark.parametrize("tail,digits", [("סלולרי 054 123 4567", "0541234567"), ("סלולרי 054-123-4567", "0541234567"), ("נייד 0541234567", "0541234567"),
                                         ("פלאפון 054 1234567", "0541234567"), ("טלפון 054-1234567", "0541234567"), (SPOKEN, "0541234567")])
def test_rules_find_the_phone_and_clean_name_and_title(tail, digits):
    r = O.parse(BASE + tail, NOW)
    assert r["phone"].replace("-", "") == digits
    assert r["name"] == "דויד מנחם" and r["title"] == "סידור פנלים ועוד צבע" and r["address"] == "רחוב היקינטון 7 תל אביב"


def test_build_does_not_take_the_rule_parsers_phone_the_model_decides_alone():
    raw = {"customer_name": "דויד מנחם", "customer_phone": None, "address": None, "title": "סידור פנלים", "items": [], "vat": "not_said",
           "visit_kind": None, "visit_local_datetime": None, "diagnosis_fee": None, "unsure": []}
    d = X.build(raw, BASE + "סלולרי 054 123 4567", NOW)[2]
    assert d["customer_phone"]["value"] is None  # no merge from the rules
    unsure = X.build({**raw, "unsure": ["customer_phone"]}, BASE + "נייד 0541234567", NOW)[2]
    assert unsure["customer_phone"]["value"] is None  # the model said it was unsure: stays empty and marked


def put_profile(client, **over):
    return client.put(f"{API}/profile", json={"full_name": "דני לוי", "business_name": "אינסטלציה דני", "phone": "050-1112222", **over}, headers=hdr(A))


def test_vat_mode_default_validation_and_voice_put_keeps_it(client):
    assert client.get(f"{API}/profile", headers=hdr(A)).json()["vat_mode"] == "add"
    assert put_profile(client, vat_mode="exempt").json()["vat_mode"] == "exempt"
    assert put_profile(client).json()["vat_mode"] == "exempt"  # no vat_mode sent (the voice flow): unchanged
    assert put_profile(client, vat_mode="weird").status_code == 422
    assert put_profile(client, vat_mode="add").json()["vat_mode"] == "add"


FULL = {"full_name": "דני לוי", "business_name": "אינסטלציה דני", "phone": "050-1112222"}


def test_wrap_full_and_empty_profile():
    t = wrap("העבודה הושלמה.", "דנה", FULL)
    assert t.startswith("שלום דנה, כאן דני לוי מאינסטלציה דני. ") and t.endswith("\nטלפון: 050-1112222")
    assert wrap("x", "דנה", {**FULL, "business_name": None}).startswith("שלום דנה, כאן דני לוי. x")
    assert wrap("x", "דנה", {"full_name": "", "business_name": "עסק", "phone": None}) == "שלום דנה, x"
    assert wrap("x", "דנה", None) == "שלום דנה, x"


def test_notification_copy_text_is_wrapped(client):
    w = open_wo(client)
    put_profile(client)
    r = post(client, f"/work-orders/{w['id']}/notifications", {"type": "portal_link"}).json()
    assert r["copy_text"].startswith("שלום ") and ", כאן דני לוי מאינסטלציה דני. " in r["copy_text"] and r["copy_text"].endswith("\nטלפון: 050-1112222")
    assert r["url"] in r["copy_text"] and "\nטלפון" not in r["message"]
    client.put(f"{API}/profile", json={"full_name": "דני"}, headers=hdr(A))
    r2 = post(client, f"/work-orders/{w['id']}/notifications", {"type": "portal_link"}).json()
    assert ", כאן דני. " in r2["copy_text"] and "טלפון" not in r2["copy_text"]


ROW = {"audience": "customer", "kind": "hours_before", "appointment_kind": "work", "appointment_status": "confirmed", "local_starts_at": "16.06.2027 10:00",
       "business_name": "אינסטלציה דני", "professional_name": "דני לוי", "professional_phone": "050-111-2222", "customer_name": "דנה כהן"}


def test_customer_reminder_is_wrapped_and_empty_profile_does_not_break():
    t = build_text(ROW)
    assert "שלום דנה כהן, כאן דני לוי מאינסטלציה דני." in t and t.endswith("\nטלפון: 050-111-2222") and len(t) <= 300
    bare = build_text({**ROW, "business_name": "", "professional_name": None, "professional_phone": None})
    assert bare.startswith("מה סיכמנו: שלום דנה כהן,") and "כאן" not in bare and "טלפון" not in bare


def test_wrap_cleans_the_profile_names():
    t = wrap("שלום.", "דנה", {"full_name": "דני\u202e<b>\nכהן", "business_name": "a.com/x", "phone": ""})
    assert "\u202e" not in t and "<" not in t and "\n" not in t and "/" not in t and "a.com" not in t
