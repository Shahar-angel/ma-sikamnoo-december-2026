"""The customer's appointment e-mail: queued when a visit is confirmed, sent through the live gate with a calendar file, updated and
cancelled under the same rules; the optional address the customer gives in the portal. Fake transports only."""
import base64
from datetime import datetime, timezone

import pytest

from app.core.config import Settings
from app.services.reminders import build_text, calendar_file
from run_local import config_js
from tests.conftest import A
from tests.helpers import API, link, open_wo, post, ptok, view
from tests.test_appointments import at, change, item, mk_ap, respond, resched
from tests.test_providers import CUSTOMER_MAIL, Net, live
from tests.test_reminders import rows, run, Spy



def confirmed(client, fake, email=CUSTOMER_MAIL, **over):
    w = open_wo(client)
    tok = link(client, w)
    ap = mk_ap(client, w, **over)
    if email:
        fake.tables["customers"][0]["email"] = email
    respond(client, tok, item(client, tok, ap["id"]), "confirm")
    return w, tok, {**ap, "version": 2}


def mails(net):
    return [b for *_, b in net.of("email") if b["to"] == [CUSTOMER_MAIL]]


def ics_of(body):
    [a] = body["attachments"]
    assert a["filename"] == "appointment.ics" and a["content_type"] == "text/calendar; charset=utf-8; method=PUBLISH"
    return base64.b64decode(a["content"]).decode()


def unfold(text):
    return text.replace("\r\n ", "")


def test_a_confirmed_visit_sends_one_email_with_the_calendar_file_and_only_once(client, fake):
    _, _, ap = confirmed(client, fake)
    assert [(r["channel"], r["audience"], r["appointment_version"]) for r in rows(fake, kind="invite")] == [("email", "customer", 2)]
    net = Net()
    live(fake, net)
    live(fake, net)
    [body] = mails(net)
    ics = unfold(ics_of(body))
    assert f"UID:appt-{ap['id']}@ma-sikamnoo\r\n" in ics and "SEQUENCE:1\r\n" in ics and "STATUS:CONFIRMED\r\n" in ics
    assert "METHOD:PUBLISH\r\n" in ics and "ORGANIZER" not in ics and "ATTENDEE" not in ics  # no reply can go anywhere
    assert "אושר" in body["text"] and "מצורף קובץ יומן" in body["text"] and "מצורף קובץ יומן" in body["html"] and "stop.html#" in body["text"]
    assert "reply_to" not in body and rows(fake, kind="invite")[0]["status"] == "sent"


def test_a_change_and_a_cancel_send_the_same_uid_with_a_higher_sequence(client, fake):
    _, _, ap = confirmed(client, fake)
    net = Net()
    live(fake, net)
    moved = resched(client, ap, at(days=9))
    live(fake, net)
    change(client, moved, "cancel")
    live(fake, net)
    first, second, third = (unfold(ics_of(b)) for b in mails(net))
    uid = f"UID:appt-{ap['id']}@ma-sikamnoo"
    seq = [int(x.split("SEQUENCE:")[1].split("\r")[0]) for x in (first, second, third)]
    assert uid in first and uid in second and uid in third and seq == sorted(set(seq))
    assert "STATUS:CANCELLED\r\n" in third and "בוטלה" in mails(net)[2]["text"]


def test_nothing_is_sent_without_an_address_and_nothing_at_all_in_simulation(client, fake):
    confirmed(client, fake, email=None)
    net = Net()
    live(fake, net)
    assert mails(net) == [] and [(r["status"], r["error_code"]) for r in rows(fake, kind="invite")] == [("skipped", "no_destination")]


def test_simulation_keeps_the_text_in_memory_and_attaches_nothing(client, fake):
    confirmed(client, fake)
    spy = Spy()
    spy.simulated = True
    run(fake, spy)
    assert any(c[1] == CUSTOMER_MAIL for c in spy.calls)  # handed to the simulation only, without a file (Spy takes none)


@pytest.mark.parametrize("why", ["removed", "not_listed"])
def test_the_gate_covers_the_calendar_email(client, fake, why):
    confirmed(client, fake)
    net = Net()
    if why == "removed":
        live(fake, Net(), messaging_open=True)  # the first message carries the removal link
        hashes = {h for c, h in fake.unsubscribe_tokens.values() if c == "email"}
        fake.optouts |= {("email", h) for h in hashes}
        fake.tables["reminders"][[r["kind"] for r in fake.tables["reminders"]].index("invite")].update(status="pending", attempts=0)
        live(fake, net)
    else:
        live(fake, net, messaging_open=False, messaging_allowlist="someone@example.test")
    assert mails(net) == [] and rows(fake, kind="invite")[0]["error_code"] == ("blocked" if why == "removed" else "not_allowed")


def test_a_visit_moved_before_the_email_left_sends_only_the_new_time(client, fake):
    _, _, ap = confirmed(client, fake)
    resched(client, ap, at(days=9))
    net = Net()
    live(fake, net)
    assert rows(fake, kind="invite")[0]["status"] == "cancelled" and len(mails(net)) == 1 and "SEQUENCE:2" in ics_of(mails(net)[0])


def test_a_calendar_read_failure_retries_and_uses_up_no_cap(client, fake, monkeypatch):
    confirmed(client, fake)
    import tests.fake_supabase as fs

    def boom(self, id):
        raise fs.Err(500, "XX000")
    monkeypatch.setattr(fs.FakeSupabase, "reminder_calendar", boom)
    net = Net()
    live(fake, net)
    r = rows(fake, kind="invite")[0]
    assert (r["status"], r["error_code"], mails(net)) == ("pending", "gate_unavailable", [])


# ---- the file itself ----
ROW = {"appointment_kind": "work", "appointment_status": "confirmed", "business_name": "דוד אינסטלציה"}
APPT = {"appointment_id": "00000000-0000-4000-8000-000000000001", "version": 3, "starts_at": "2027-03-26T07:00:00+00:00",
        "duration_minutes": 60, "location": "הרצל 10/3, תל אביב", "updated_at": "2027-01-01T00:00:00+00:00"}


def test_hebrew_place_escaping_and_folding():
    ics = calendar_file({**ROW, "business_name": "אבי; ובניו, " + "שיפוצים " * 6}, {**APPT, "location": "הרצל 10/3, קומה 2; " + "דירה " * 30})
    assert all(len(line.encode()) <= 75 for line in ics.split("\r\n")) and ics.endswith("\r\n")
    flat = unfold(ics)
    assert "LOCATION:הרצל 10/3\\, קומה 2\\; " in flat and "SUMMARY:ביקור לעבודה - אבי\\; ובניו\\," in flat and "SEQUENCE:2\r\n" in flat


def test_injection_in_the_place_or_the_business_adds_no_property_and_no_link():
    bad = "רחוב 1\r\nATTENDEE:mailto:x@evil.test\r\nBEGIN:VEVENT https://evil.test/a evil.com"
    flat = unfold(calendar_file({**ROW, "business_name": bad}, {**APPT, "location": bad}))
    assert not [line for line in flat.split("\r\n") if line.startswith(("ATTENDEE", "ORGANIZER", "URL"))]
    assert flat.count("BEGIN:VEVENT") >= 1 and flat.split("\r\n").count("BEGIN:VEVENT") == 1
    assert "https://" not in flat and "evil.test/" not in flat and "evil.com" not in flat


@pytest.mark.parametrize("utc,local", [("2027-03-25T08:00:00+00:00", "25.03.2027 10:00"), ("2027-03-26T07:00:00+00:00", "26.03.2027 10:00"),
                                       ("2027-10-30T07:00:00+00:00", "30.10.2027 10:00"), ("2027-10-31T08:00:00+00:00", "31.10.2027 10:00")])
def test_the_file_is_in_utc_and_matches_the_israeli_time_across_dst(utc, local):
    from app.services.reminders import local_text
    d = datetime.fromisoformat(utc).astimezone(timezone.utc)
    assert local_text(d) == local
    assert f"DTSTART:{d:%Y%m%dT%H%M%S}Z\r\n" in calendar_file(ROW, {**APPT, "starts_at": utc})


def test_the_invite_text_is_for_the_customer_only():
    row = {**ROW, "audience": "customer", "kind": "invite", "local_starts_at": "26.03.2027 10:00"}
    assert "ביקור לעבודה ב-26.03.2027 בשעה 10:00 אושר." in build_text(row)
    with pytest.raises(ValueError):
        build_text({**row, "audience": "professional"})


# ---- the address the customer may give when approving ----
@pytest.fixture
def mail_on(make_client):
    return make_client(customer_email=True)


def answer(client, fake, email, response="confirm", expect=200, existing=None):
    w = open_wo(client)
    tok = link(client, w)
    ap = mk_ap(client, w)
    if existing:
        fake.tables["customers"][0]["email"] = existing
    assert view(client, tok)["has_email"] is bool(existing)
    respond(client, tok, item(client, tok, ap["id"]), response, expect, email=email)
    return tok, fake.tables["customers"][0].get("email")


def test_the_customers_address_is_saved_on_approval_and_never_returned(mail_on, fake):
    tok, stored = answer(mail_on, fake, CUSTOMER_MAIL)
    assert stored == CUSTOMER_MAIL
    v = view(mail_on, tok)
    assert v["has_email"] is True and CUSTOMER_MAIL not in str(v)
    assert not [a for a in fake.tables["audit_log"] if CUSTOMER_MAIL in str(a)]


def test_a_link_holder_never_replaces_an_address(mail_on, fake):
    assert answer(mail_on, fake, "other@example.test", existing=CUSTOMER_MAIL)[1] == CUSTOMER_MAIL


@pytest.mark.parametrize("email,response", [("not-an-address", "confirm"), ("a@b.test\r\nBcc: c@d.test", "confirm"), ("a@b.test,c@d.test", "confirm"),
                                            ("", "confirm"), ("x" * 250 + "@b.test", "confirm"), (CUSTOMER_MAIL, "decline")])
def test_a_bad_address_or_an_answer_that_is_not_an_approval_is_refused(mail_on, fake, email, response):
    assert answer(mail_on, fake, email, response, expect=422)[1] is None


def test_while_customer_email_is_off_the_portal_address_is_ignored_and_the_approval_stands(make_client, fake):
    client = make_client()
    w = open_wo(client)
    tok = link(client, w)
    ap = mk_ap(client, w)
    respond(client, tok, item(client, tok, ap["id"]), "confirm", email=CUSTOMER_MAIL)
    assert fake.tables["customers"][0].get("email") is None and CUSTOMER_MAIL not in str(fake.tables["audit_log"])


@pytest.mark.parametrize("value,ok", [("", False), ("on", True), ("off", None), ("ON", None), ("true", None)])
def test_customer_email_setting_is_on_or_blank(monkeypatch, value, ok):
    monkeypatch.setenv("SUPABASE_URL", "https://x.example.test")
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "k")
    monkeypatch.setenv("CUSTOMER_EMAIL", value)
    if ok is None:
        with pytest.raises(RuntimeError, match="CUSTOMER_EMAIL"):
            Settings.from_env()
    else:
        assert Settings.from_env().customer_email is ok
        assert f'"customerEmail": {str(ok).lower()}' in config_js(Settings.from_env())
