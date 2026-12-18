"""Owner's final batch: Hebrew dates, English-only e-mail, the profile's website and e-mail, the group voice fields, answered visits, "מעודכנת" and "העבודה החלה" on the portal."""
from datetime import datetime, timezone

import pytest

from app.agents import hebrew as H, opening as O
from app.api.ai import email_en
from tests.conftest import hdr
from tests.helpers import API, decide, link, open_wo, post, ptok, submit, view
from tests.test_appointments import at, item, mk_ap, respond
from tests.test_auth import err

NOW = datetime(2026, 12, 16, 9, 0, tzinfo=timezone.utc)  # Wednesday 16.12.2026, 11:00 in Israel


# ---- item 5: the DATE of a spoken visit (the root cause: the date words were not understood while the hour was, and a day number was read as an hour) ----
@pytest.mark.parametrize("text,date,time", [
    ("מחר בעשר", "2026-12-17", "10:00"), ("מחרתיים בשתיים", "2026-12-18", "14:00"), ("יום שלישי בעשר", "2026-12-22", "10:00"),
    ("ביום שלישי הקרוב בשעה 10", "2026-12-22", "10:00"), ("בשלישי בעשר", "2026-12-22", "10:00"), ("יום ג' בעשר", "2026-12-22", "10:00"), ("בראשון הקרוב ב-9", "2026-12-20", "09:00"),
    ("ב-20 לחודש בעשר", "2026-12-20", "10:00"), ("העשרים לחודש בשעה עשר", "2026-12-20", "10:00"), ("בעשרים בחודש בשעה 10", "2026-12-20", "10:00"),
    ("ב 20 בדצמבר בעשר", "2026-12-20", "10:00"), ("20 בדצמבר בשמונה בבוקר", "2026-12-20", "08:00"), ("בעשרים בדצמבר בעשר", "2026-12-20", "10:00"),
    ("ב-3 בינואר בעשר", "2027-01-03", "10:00"), ("5 בינואר 2028 בעשר", "2028-01-05", "10:00"), ("20.12 בעשר", "2026-12-20", "10:00"), ("20/12 בעשר", "2026-12-20", "10:00"),
    ("עוד יומיים בעשר", "2026-12-18", "10:00"), ("בעוד שלושה ימים בתשע", "2026-12-19", "09:00"), ("ב-10 לחודש בעשר", "2027-01-10", "10:00"),
])
def test_when_parts_reads_the_date_and_the_hour(text, date, time):
    assert O.when_parts(text, NOW) == (date, time)


@pytest.mark.parametrize("text,expected", [("בעשר", (None, "10:00")), ("מחר", ("2026-12-17", None)), ("31 בנובמבר בעשר", (None, "10:00")), ("שלום", (None, None))])
def test_when_parts_does_not_guess(text, expected):
    assert O.when_parts(text, NOW) == expected


def test_the_day_number_is_never_an_hour():
    d, used = H.find_date(H.tokens("ב-20 בדצמבר בעשר"), H.to_local(NOW))
    assert d.isoformat() == "2026-12-20" and H.find_time(H.tokens("ב-20 בדצמבר בעשר"), used) == (10, 0)
    assert H.find_time(H.tokens("ב-20 בדצמבר בעשר")) == (20, 0)  # without the date words hidden, this was the bug


def test_field_text_datetime_route_gets_date_and_time(client):
    for said, d in (("ב-20 לחודש בעשר", "2026-12-20"), ("מחר בעשר", "2026-12-17")):
        r = post(client, "/ai/field-text", {"kind": "datetime", "text": said})
        assert r.status_code == 200 and r.json()["time"] == "10:00" and r.json()["date"] is not None, r.text


def test_the_model_that_forgot_the_date_is_filled_by_the_rules():
    from app.agents.extract import fill_when
    raw = {"visit_kind": "work", "visit_local_datetime": None, "unsure": []}
    assert fill_when(raw, "אבוא ב-20 לחודש בעשר", NOW)["visit_local_datetime"] == "2026-12-20T10:00"
    assert fill_when(raw, "אבוא בעשר", NOW)["visit_local_datetime"] is None  # an hour without a day stays a question
    assert fill_when({**raw, "unsure": ["visit"]}, "אבוא מחר בעשר", NOW)["visit_local_datetime"] is None  # the model said it is not sure: kept
    assert fill_when({**raw, "visit_local_datetime": "2026-12-25T09:00"}, "מחר בעשר", NOW)["visit_local_datetime"] == "2026-12-25T09:00"


# ---- item 1: e-mail by voice is English only ----
@pytest.mark.parametrize("said,want", [("Shahar at gmail dot com", "shahar@gmail.com"), ("shahar@gmail.com.", "shahar@gmail.com"), ("john dot smith at outlook dot co dot il", "john.smith@outlook.co.il"),
                                       ("shahar underscore angel at gmail dot com", "shahar_angel@gmail.com"), ("שחר at gmail dot com", None), ("shahar at gmail", None),
                                       ("דנה שטרודל גימייל נקודה קום", None), ("", None), ("a at b dot c", None)])
def test_email_en(said, want):
    assert email_en(said) == want


def test_email_route_never_fills_a_hebrew_value(client):
    assert post(client, "/ai/field-text", {"kind": "email", "text": "dana at gmail dot com"}).json()["value"] == "dana@gmail.com"
    assert post(client, "/ai/field-text", {"kind": "email", "text": "דנה at gmail dot com"}).json()["value"] == ""


def test_group_fields_one_recording_fills_the_group(client):
    r = post(client, "/ai/field-text", {"kind": "profile", "text": "קוראים לי יוסי כהן, אינסטלציה כהן, 050-1234567"}).json()["fields"]
    assert r == {"full_name": "יוסי כהן", "business_name": "אינסטלציה כהן", "phone": "050-1234567"}
    r = post(client, "/ai/field-text", {"kind": "person", "text": "שם איש הקשר דנה לוי טלפון אפס חמש שתיים אחד שתיים שלוש ארבע חמש שש שבע"}).json()["fields"]
    assert r == {"name": "דנה לוי", "phone": "052-1234567"}
    assert post(client, "/ai/field-text", {"kind": "profile", "text": "שלום"}).json()["fields"] == {}  # nothing understood: nothing invented


# ---- item 2: the website and the owner's e-mail ----
def put(client, **over):
    return client.put(f"{API}/profile", json={"full_name": "דני לוי", **over}, headers=hdr())


def test_website_is_normalised_validated_and_clearable(client):
    assert put(client, website="example.co.il").json()["website"] == "https://example.co.il"
    assert put(client, website="http://shop.example.com/a?b=1").json()["website"] == "http://shop.example.com/a?b=1"
    assert put(client, full_name="דני").json()["website"] == "http://shop.example.com/a?b=1"  # not sent: unchanged
    assert put(client, website=None).json()["website"] is None  # sent as null: cleared
    for bad in ("javascript:alert(1)", "javascript:alert(1).x", "data:text/html,x", "mailto:a@b.co", "ftp://a.co", "https://a b.co", "https://x.co/<script>", "nodot", "https://a.co/" + "x" * 200, "", "https://user@evil.co"):
        assert put(client, website=bad).status_code == 422, bad


def test_website_pattern_is_linear_on_a_long_hostile_host():
    import time
    from app.schemas.base import _URL
    assert _URL.match("https://a.co") and _URL.match("https://a.b.c.co:8080/x?y#z") and not _URL.match("https://a..co") and not _URL.match("https://.a.co")
    t = time.perf_counter()
    assert not _URL.match("https://" + "a" * 190)  # no dot at all: the old pattern tried every split of the host
    assert not _URL.match("https://" + "a." * 95 + " ")
    assert time.perf_counter() - t < 0.05


def test_owner_email_english_only_and_clearable(client):
    assert put(client, owner_email="me@example.test").json()["owner_email"] == "me@example.test"
    assert put(client, full_name="דני").json()["owner_email"] == "me@example.test"
    assert put(client, owner_email=None).json()["owner_email"] is None
    for bad in ("דנה@example.test", "me@דוגמה.test", "not-an-email", "a@b", "<b>@x.co"):
        assert put(client, owner_email=bad).status_code == 422, bad
    assert put(client, a11y_contact_email="דנה@example.test").status_code == 422


def test_the_portal_carries_the_website_and_the_start_of_work(client):
    put(client, website="example.co.il")
    w = open_wo(client)
    tok = link(client, w)
    v = view(client, tok)
    assert v["professional"]["website"] == "https://example.co.il" and v["work_order"]["in_progress"] is False
    assert client.patch(f"{API}/work-orders/{w['id']}", json={"status": "in_progress"}, headers=hdr()).status_code == 200
    assert view(client, tok)["work_order"]["in_progress"] is True


# ---- item 6: an answered visit is information only, and the server refuses a second answer ----
def test_answered_visit_has_no_actions_and_refuses_another_answer(client, fake):
    w = open_wo(client)
    tok = link(client, w)
    ap = mk_ap(client, w)
    it = item(client, tok, ap["id"])
    assert it["actions"] == ["confirm", "decline", "other_time"]
    respond(client, tok, it, "confirm")
    now = item(client, tok, ap["id"])
    assert now["status"] == "confirmed" and now["actions"] == [] and not now["awaiting_response"] and "view_hash" not in now
    for response in ("confirm", "decline", "other_time"):  # the same version, the old hash, a made-up one: refused each time
        for h in (it["view_hash"], "0" * 64):
            r = client.post(f"{API}/portal/appointments/{ap['id']}/response", json={"version": now["version"], "view_hash": h, "response": response, **({"requested_starts_at": "2030-01-01T10:00:00Z"} if response == "other_time" else {})}, headers=ptok(tok))
            assert r.status_code in (409, 422), (response, r.text)
    assert fake.tables["appointments"][0]["status"] == "confirmed"
    # declined and "another time" are answers too: no buttons afterwards
    d = mk_ap(client, w, starts_at=at(9).strftime("%Y-%m-%dT%H:%M:%SZ"))
    respond(client, tok, item(client, tok, d["id"]), "decline")
    assert item(client, tok, d["id"])["actions"] == []


# ---- item 8: a new estimate after a rejection is "מעודכנת" ----
def test_estimate_after_a_rejection_is_marked_revised(client):
    w = open_wo(client)
    items = [{"kind": "labor", "description": "עבודה", "amount": "200"}]
    first = post(client, f"/work-orders/{w['id']}/agreements", {"items": items, "add_vat": False, "is_estimate": True, "terms": "הצעה"}).json()
    submit(client, "agreements", first)
    tok = link(client, w)
    cur = view(client, tok)["agreements"][-1]
    assert cur["revised"] is False
    assert decide(client, tok, "agreement", cur, "rejected").status_code == 200
    second = post(client, f"/work-orders/{w['id']}/agreements", {"items": items, "add_vat": False, "is_estimate": True, "terms": "הצעה"}).json()
    submit(client, "agreements", second)
    ags = view(client, tok)["agreements"]
    assert [(a["status"], a["revised"]) for a in ags] == [("rejected", False), ("pending", True)]
