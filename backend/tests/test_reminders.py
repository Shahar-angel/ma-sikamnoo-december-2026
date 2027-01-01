"""P4b round 3: reminders. The sender (simulation only), the texts, run_once, the one-shot script and the API for the prefs."""
import asyncio
import logging
import re
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest

from app.core.config import Settings
from app.core.errors import AppError
from app.main import create_app
from app.services import messaging
from app.services.messaging import SimulatedSender, get_sender, normalize_phone
from app.services.reminders import build_text, clean, local_text, run_once
from app.services.supabase import SupabaseFactory
from tests.conftest import A, B, SECRET_VALUE, hdr, settings
from tests.helpers import link, open_wo, post
from tests.reminder_flow import reminder_story
from tests.test_appointments import item, mk_ap, respond
from tests.test_auth import err
from tests.test_api import CUST


@pytest.fixture(autouse=True)
def one_part_routes(monkeypatch):
    """These tests answer one part at a time; the guard that forbids it while more waits has its own tests (test_one_answer)."""
    monkeypatch.setattr("app.services.portal._alone", lambda *a: None)

API = "/api/v1"


def run(fake, sender, limit=50):
    async def go():
        async with httpx.AsyncClient(transport=fake.transport()) as http:
            return await run_once(SupabaseFactory(http, settings()), sender, limit)
    return asyncio.run(go())


def rows(fake, **match):
    return [r for r in fake.tables["reminders"] if all(r[k] == v for k, v in match.items())]


def moved(client, w, tok, minutes=0):
    """An appointment the customer confirmed and the professional then moved: the customer's 'changed' notices are due now
    (customers are only written to after they answered once)."""
    ap = mk_ap(client, w)
    respond(client, tok, item(client, tok, ap["id"]), "confirm")
    r = post(client, f"/appointments/{ap['id']}/reschedule", {"version": 2, "starts_at": (datetime.now(timezone.utc).replace(second=0, microsecond=0) + timedelta(days=9, minutes=minutes)).isoformat()})
    assert r.status_code == 200, r.text
    return ap


def changed(client):
    w = open_wo(client)
    return w, moved(client, w, link(client, w))


class Spy:
    simulated = False

    def __init__(self, result=None, boom=None):
        self.calls, self.result, self.boom = [], result, boom

    def check(self, channel, to):  # everything is allowed: the live gate's local half is tested in test_providers.py
        return to, None

    def dest_hash(self, channel, dest):
        return "a" * 64

    def fingerprint(self):
        return "f" * 64

    async def send(self, channel, to, text, ref, link=None):
        self.calls.append((channel, to, text))
        if self.boom:
            raise self.boom
        return self.result


# ---- the sender ----
@pytest.mark.parametrize("raw,want", [
    ("050-1234567", "+972501234567"), ("0501234567", "+972501234567"), ("050 123 4567", "+972501234567"), ("+972501234567", "+972501234567"),
    ("972501234567", "+972501234567"), ("00972501234567", "+972501234567"), ("+972-50-123-4567", "+972501234567"), ("(050) 123-4567", "+972501234567"),
    ("0541234567", "+972541234567"), ("058.123.4567", "+972581234567"),
    ("03-1234567", None), ("021234567", None), ("0771234567", None), ("+14155550123", None), ("0044 7911 123456", None), ("12345", None), ("", None),
    ("+9725012345678", None), ("05012345", None), ("05012345a7", None), ("050-123-4567; drop", None), ("+972 0501234567", None), ("5012345678", None),
    (None, None), (501234567, None),
])
def test_phone_normalisation_matrix(raw, want):
    assert normalize_phone(raw) == want


def test_simulated_sender_results_and_no_network(monkeypatch):
    import socket

    def no_net(*a, **k):
        raise AssertionError("the simulated sender must not touch the network")

    s = SimulatedSender()
    assert s.simulated is True

    async def go():  # patched inside the running loop, which needs its own socket pair
        monkeypatch.setattr(socket.socket, "connect", no_net)
        send = s.send
        r = await send("sms", "050-1234567", "טקסט")
        assert (r.outcome, r.code) == ("sent", None) and r.provider_id.startswith("sim-")
        assert await send("sms", "03-1234567", "x") == messaging.failed("invalid_phone")
        assert await send("sms", "+14155550123", "x") == messaging.failed("invalid_phone")
        assert (await send("email", "a@b.co", "x")).outcome == "sent"
        for bad in ("a@b", "no at.com", "<a@b.co", "a@@b.co", "", "a b@c.co", "a@b.co,c@d.co", "a@b.co;c@d.co", '"a"@b.co', "a@b.co\n", "a@b@c.co",
                    "a'b@c.co", "a@b.co\x00", "a\r\nBcc: x@y.co@b.co"):
            assert await send("email", bad, "x") == messaging.failed("invalid_email"), bad
        assert await send("whatsapp", "x", "x") == messaging.failed("invalid_channel")

    asyncio.run(go())
    assert [c for c, _, _ in s.outbox] == ["sms", "email"]  # failures are not kept
    assert s.outbox[0][1] == "+972501234567"
    src = Path(messaging.__file__).read_text(encoding="utf-8")
    assert not re.search(r"^\s*(import|from)\s+(httpx|socket|smtplib|requests|urllib)", src, re.M), "no transport imported"
    assert [messaging.retry("x").outcome, messaging.unknown("x").outcome, messaging.sent("p").provider_id] == ["retry", "unknown", "p"]


@pytest.mark.parametrize("blank", ["", "  ", "\t"])
def test_messaging_setting_blank_means_simulated(monkeypatch, blank):
    monkeypatch.setenv("SUPABASE_URL", "https://p.supabase.test")
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "dummy")
    monkeypatch.setenv("MESSAGING", blank)
    assert Settings.from_env().messaging == "simulated"
    monkeypatch.setenv("MESSAGING", " SIMULATED ")
    assert Settings.from_env().messaging == "simulated"
    monkeypatch.delenv("MESSAGING")
    assert Settings.from_env().messaging == "simulated"


@pytest.mark.parametrize("name", ["twilio", "sms", "real", "simulated2", "none"])
def test_messaging_setting_other_value_stops_startup(monkeypatch, name, fake):
    monkeypatch.setenv("SUPABASE_URL", "https://p.supabase.test")
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "dummy")
    monkeypatch.setenv("MESSAGING", name)
    s = Settings.from_env()  # the value is parsed; the refusal is at startup, naming only the setting
    for fn in (lambda: get_sender(s.messaging), lambda: create_app(settings(messaging=name), fake.transport())):
        with pytest.raises(RuntimeError, match="MESSAGING") as e:
            fn()
        assert name not in str(e.value)
    assert isinstance(get_sender("simulated"), SimulatedSender)


# ---- the texts ----
ROW = {"audience": "customer", "kind": "hours_before", "channel": "sms", "appointment_kind": "work", "appointment_status": "confirmed",
       "local_starts_at": "16.06.2027 10:00", "business_name": "אינסטלציה דוד", "professional_phone": "050-000-0000", "customer_name": "דנה כהן"}
FORBIDDEN = ("מחר", "היום", "http", "www", "₪", "מע\"מ", "רחוב", "token", "#")


@pytest.mark.parametrize("audience,kind,status", [(au, k, st) for au in ("customer", "professional")
                                                  for k in ("day_before", "hours_before", "changed", "cancelled", "response")
                                                  for st in ("proposed", "confirmed", "declined", "change_requested", "cancelled")
                                                  if (au, k) in {("customer", "day_before"), ("customer", "hours_before"), ("customer", "changed"),
                                                                 ("customer", "cancelled"), ("professional", "day_before"),
                                                                 ("professional", "hours_before"), ("professional", "response")}])
def test_texts_have_the_content_and_nothing_else(audience, kind, status):
    if (audience, kind) == ("professional", "response") and status in ("proposed", "cancelled"):
        with pytest.raises(ValueError):
            build_text({**ROW, "audience": audience, "kind": kind, "appointment_status": status})
        return
    t = build_text({**ROW, "audience": audience, "kind": kind, "appointment_status": status})
    assert "16.06.2027 בשעה 10:00" in t and len(t) <= 300 and t.startswith("מה סיכמנו: ")
    assert not [w for w in FORBIDDEN if w in t]
    if audience == "customer":
        assert ("אינסטלציה דוד" in t) and t.startswith("מה סיכמנו: שלום דנה כהן, כאן ")
        assert t.endswith("\nטלפון: 050-000-0000")  # the phone closes every customer message
    else:
        assert "דנה כהן" in t and "אינסטלציה" not in t and "050" not in t


def test_changed_text_wording():
    pending = build_text({**ROW, "kind": "changed", "appointment_status": "proposed"})
    assert "בקישור שכבר קיבלתם" in pending and "ממתין לאישור" in pending
    delayed = build_text({**ROW, "kind": "changed", "appointment_status": "confirmed"})
    assert delayed.startswith("מה סיכמנו: שלום דנה כהן, כאן אינסטלציה דוד. המועד של ביקור לעבודה עודכן ל-16.06.2027 בשעה 10:00. אין צורך באישור נוסף.") and "התעכבה" not in delayed and "קישור" not in delayed
    assert "בוטל." in build_text({**ROW, "kind": "cancelled", "appointment_status": "cancelled"})
    p = {**ROW, "audience": "professional", "kind": "response"}
    assert "אישר" in build_text({**p, "appointment_status": "confirmed"})
    assert "דחה" in build_text({**p, "appointment_status": "declined"})
    assert "ביקש מועד אחר" in build_text({**p, "appointment_status": "change_requested"})
    assert "ביקור אבחון" in build_text({**ROW, "appointment_kind": "diagnosis"})
    assert "050" not in build_text({**ROW, "professional_phone": None})
    with pytest.raises(ValueError):
        build_text({**ROW, "kind": "unknown_kind"})


def test_text_injection_is_neutralised():
    evil = "דוד\r\nBcc: x@evil.test\n<script>alert(1)</script>\x00\u2028 http://evil.test"
    for aud in ("customer", "professional"):
        t = build_text({**ROW, "audience": aud, "kind": "day_before", "business_name": evil, "customer_name": evil, "professional_phone": evil})
        assert not re.search(r"[\x00-\x1f\x7f\u2028<>]", t), repr(t)
        assert len(t) <= 300
    assert clean("  a \n\t b  <i>") == "a b i"
    assert clean("a\u202eb\u200bc\u00ADd\ufeffe") == "a b c d e"  # bidi override, zero-width space, soft hyphen, BOM
    assert clean("evil.com/x www.evil.co.il http://x.y\\z") == "evil com x www evil co il http: x y z"
    assert clean("י. כהן ושות") == "י. כהן ושות"  # ordinary names stay readable
    assert clean("דוד.com") == "דוד com"
    for phone in ("050-000-0000", "+972 50 123 4567", "03-123-4567"):
        assert phone in build_text({**ROW, "professional_phone": phone})
    for phone in ("evil.com", "0\n50-000-0000", "050-000-0000 http://x", "12345", "+" * 10, "\u0660\u0665\u0660\u0661\u0662\u0663\u0664\u0665\u0666\u0667"):
        assert phone not in build_text({**ROW, "professional_phone": phone}), phone
    t = build_text({**ROW, "business_name": "SECURE-BANK: זכית! http://evil.test"})
    assert t.startswith("מה סיכמנו: ") and "://" not in t
    assert len(clean("x" * 500)) == 60
    assert len(build_text({**ROW, "business_name": "ב" * 5000, "professional_phone": "9" * 5000})) <= 300
    assert build_text({**ROW, "business_name": None, "customer_name": None, "professional_phone": None})


def test_local_text_follows_the_israeli_clock():
    f = lambda y, m, d, h, mi=0: local_text(datetime(y, m, d, h, mi, tzinfo=timezone.utc))
    assert f(2027, 1, 15, 8) == "15.01.2027 10:00"  # winter UTC+2
    assert f(2027, 6, 15, 7) == "15.06.2027 10:00"  # summer UTC+3
    assert f(2027, 3, 25, 23, 59) == "26.03.2027 01:59" and f(2027, 3, 26, 0) == "26.03.2027 03:00"  # forward at 02:00 on the Friday
    assert f(2027, 10, 30, 22, 59) == "31.10.2027 01:59" and f(2027, 10, 30, 23) == "31.10.2027 01:00"  # back at 02:00 on the Sunday


# ---- run_once ----
def test_run_once_sends_the_notice_simulated_and_only_once(client, fake):
    w, ap = changed(client)
    s = SimulatedSender()
    assert run(fake, s) == Counter(claimed=1, sent=1)  # the customer has no e-mail: that row is skipped by the database
    sms = rows(fake, appointment_id=ap["id"], channel="sms", kind="changed")[0]
    assert (sms["status"], sms["simulated"], sms["error_code"], sms["attempts"]) == ("sent", True, None, 1) and sms["provider_message_id"].startswith("sim-")
    assert [(r["status"], r["error_code"]) for r in rows(fake, appointment_id=ap["id"], channel="email", kind="changed")] == [("skipped", "no_destination")]
    [(channel, to, text)] = s.outbox
    assert (channel, to) == ("sms", "+972501234567") and "בקישור שכבר קיבלתם" in text
    assert run(fake, s) == Counter() and len(s.outbox) == 1
    assert set(rows(fake)[0]) == {"id", "owner_id", "work_order_id", "appointment_id", "appointment_version", "audience", "channel", "kind", "send_at", "starts_at",
                                  "status", "attempts", "claimed_at", "finished_at", "provider_message_id", "simulated", "error_code", "created_at"}


def test_run_once_tells_the_professional_about_a_response(client, fake):
    fake.auth_emails[A] = "pro@example.test"
    w = open_wo(client)
    ap = mk_ap(client, w)
    tok = link(client, w)
    respond(client, tok, item(client, tok, ap["id"]), "confirm")
    s = SimulatedSender()
    assert run(fake, s) == Counter(claimed=1, sent=1)  # the profile has no phone: only the e-mail goes
    [(channel, to, text)] = s.outbox
    assert (channel, to) == ("email", "pro@example.test") and text.startswith("מה סיכמנו: דנה כהן אישר את ביקור לעבודה")
    assert len(rows(fake, kind="hours_before", status="pending")) == 4 and len(rows(fake, kind="day_before", status="pending")) == 4  # not due yet


def test_sender_exception_means_unknown_and_never_a_second_send(client, fake, caplog_all):
    w, ap = changed(client)
    spy = Spy(boom=RuntimeError("connection reset while sending +972501234567 to דנה"))
    assert run(fake, spy) == Counter(claimed=1, unknown=1)
    sms = rows(fake, appointment_id=ap["id"], channel="sms", kind="changed")[0]
    assert (sms["status"], sms["error_code"], sms["attempts"], sms["simulated"]) == ("unknown", "sender_error", 1, False)
    assert run(fake, spy) == Counter() and len(spy.calls) == 1
    logs = caplog_all.text
    assert "connection reset" not in logs and "972501234567" not in logs and "דנה" not in logs


def test_a_bad_answer_from_the_sender_is_unknown_too(client, fake):
    changed(client)
    assert run(fake, Spy(result="sent")) == Counter(claimed=1, unknown=1)


def test_sure_failure_retries_with_backoff_then_fails_after_three(client, fake):
    w, ap = changed(client)
    spy = Spy(result=messaging.retry("timeout"))
    sms = lambda: rows(fake, appointment_id=ap["id"], channel="sms", kind="changed")[0]
    for n in (1, 2):
        assert run(fake, spy) == Counter(claimed=1, retry=1)
        r = sms()
        assert (r["status"], r["attempts"], r["error_code"], r["claimed_at"]) == ("pending", n, "timeout", None)
        wait = datetime.fromisoformat(r["send_at"]) - datetime.now(timezone.utc)
        assert timedelta(minutes=5 * n - 1) < wait < timedelta(minutes=5 * n + 1)
        assert run(fake, spy) == Counter()  # not due yet
        r["send_at"] = (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat()
    assert run(fake, spy) == Counter(claimed=1, retry=1)
    assert (sms()["status"], sms()["attempts"], sms()["error_code"]) == ("failed", 3, "timeout")
    assert run(fake, spy) == Counter() and len(spy.calls) == 3


def test_a_sure_failure_from_the_sender_is_final(client, fake):
    w, ap = changed(client)
    assert run(fake, Spy(result=messaging.failed("invalid_phone"))) == Counter(claimed=1, failed=1)
    assert [(r["status"], r["error_code"]) for r in rows(fake, appointment_id=ap["id"], channel="sms", kind="changed")] == [("failed", "invalid_phone")]


def test_a_landline_in_the_profile_is_never_sent(client, fake):
    c = client.post(f"{API}/customers", json={**CUST, "phone": "03-1234567"}, headers=hdr()).json()
    wo = client.post(f"{API}/work-orders", json={"customer_id": c["id"], "title": "x"}, headers=hdr()).json()
    client.patch(f"{API}/work-orders/{wo['id']}", json={"status": "open"}, headers=hdr())
    ap = moved(client, wo, link(client, wo))
    s = SimulatedSender()
    assert run(fake, s) == Counter(claimed=1, failed=1) and s.outbox == []
    assert rows(fake, appointment_id=ap["id"], channel="sms", kind="changed")[0]["error_code"] == "invalid_phone"


def test_nothing_goes_to_a_customer_who_never_answered(client, fake):
    w = open_wo(client)
    ap = mk_ap(client, w)
    post(client, f"/appointments/{ap['id']}/reschedule", {"version": 1, "starts_at": (datetime.now(timezone.utc).replace(second=0, microsecond=0) + timedelta(days=9)).isoformat()})
    s = SimulatedSender()
    assert run(fake, s) == Counter() and s.outbox == []
    assert {(r["status"], r["error_code"]) for r in rows(fake, appointment_id=ap["id"])} == {("skipped", "no_contact")}


def test_an_unconfirmed_professional_email_is_not_used(client, fake):
    fake.auth_emails[A] = "pro@example.test"
    fake.auth_unconfirmed.add(A)
    w = open_wo(client)
    ap = mk_ap(client, w)
    tok = link(client, w)
    respond(client, tok, item(client, tok, ap["id"]), "confirm")
    s = SimulatedSender()
    assert run(fake, s) == Counter()  # no phone either
    assert {(r["channel"], r["error_code"]) for r in rows(fake, appointment_id=ap["id"], kind="response")} == {("sms", "no_destination"), ("email", "no_destination")}


def test_failure_to_record_the_result_never_causes_a_resend(client, fake):
    w, ap = changed(client)
    spy = Spy(result=messaging.sent("p-1"))
    fake.fail, fake.fail_table = "down", "rpc/finish_reminder"
    assert run(fake, spy) == Counter(claimed=1, sent=1, finish_errors=1)
    fake.fail = None
    sms = rows(fake, appointment_id=ap["id"], channel="sms", kind="changed")[0]
    assert sms["status"] == "sending"
    assert run(fake, spy) == Counter() and len(spy.calls) == 1  # still in flight: nobody else picks it up
    sms["claimed_at"] = (datetime.now(timezone.utc) - timedelta(minutes=11)).isoformat()
    assert run(fake, spy) == Counter() and len(spy.calls) == 1
    assert (sms["status"], sms["error_code"]) == ("unknown", "lost")  # and it stays unknown, never retried
    assert run(fake, spy) == Counter() and len(spy.calls) == 1


def test_finish_that_returns_false_is_counted(client, fake):
    w, ap = changed(client)
    spy = Spy(result=messaging.sent("p-1"))
    orig = fake.finish_reminder
    fake.finish_reminder = lambda b: False
    assert run(fake, spy)["finish_errors"] == 1
    fake.finish_reminder = orig


def test_claim_failure_is_an_error_not_silence(client, fake):
    changed(client)
    fake.fail, fake.fail_table = 500, "rpc/claim_reminders"
    with pytest.raises(AppError):
        run(fake, SimulatedSender())
    assert rows(fake, status="pending")  # untouched


def test_batches_loop_until_nothing_is_due(client, fake):
    w, ap = changed(client)
    tok = link(client, w)
    for i in range(5):  # more due rows than one batch of 2 holds
        moved(client, w, tok, minutes=i + 1)
    s = SimulatedSender()
    assert run(fake, s, limit=2) == Counter(claimed=6, sent=6)
    assert len(s.outbox) == 6


def test_logs_carry_ids_counters_and_codes_only(client, fake, caplog_all):
    fake.auth_emails[A] = "pro@example.test"
    w, ap = changed(client)
    run(fake, SimulatedSender())
    run(fake, Spy(result=messaging.failed("invalid_phone")))
    text = caplog_all.text
    for leak in ("972501234567", "050-123-4567", "501234567", "דנה", "כהן", "pro@example.test", "@", SECRET_VALUE, "בקישור", "תזכורת"):
        assert leak not in text, leak
    assert re.search(r"reminder [0-9a-f-]{36} sent -", text)


# ---- the script ----
def test_run_reminders_script(client, fake, capsys, monkeypatch):
    import run_reminders
    changed(client)
    assert asyncio.run(run_reminders.run(settings(), fake.transport())) == 0
    assert "reminders: claimed=1 sent=1" in capsys.readouterr().out
    assert asyncio.run(run_reminders.run(settings(), fake.transport())) == 0
    assert "nothing due" in capsys.readouterr().out
    fake.fail, fake.fail_table = 500, "rpc/claim_reminders"
    changed(client)
    assert asyncio.run(run_reminders.run(settings(), fake.transport())) == 1
    out = capsys.readouterr().out
    assert "failed" in out and "secret" not in out.lower()
    fake.fail = None

    def refuse(request):
        raise AssertionError("no request may be made")

    assert asyncio.run(run_reminders.run(settings(messaging="twilio"), httpx.MockTransport(refuse))) == 1
    assert "twilio" not in capsys.readouterr().out
    for var in ("SUPABASE_URL", "SUPABASE_PUBLISHABLE_KEY"):
        monkeypatch.delenv(var, raising=False)
    assert run_reminders.main() == 1
    assert "SUPABASE_URL" in capsys.readouterr().out
    src = Path(run_reminders.__file__).read_text(encoding="utf-8")
    assert "dotenv" not in src and "open(" not in src and ".env" not in src


def test_no_http_route_sends():
    import importlib
    import pkgutil

    import app.api
    paths = set()
    for m in pkgutil.iter_modules(app.api.__path__):
        mod = importlib.import_module(f"app.api.{m.name}")
        router = getattr(mod, "router", None)
        if router is not None:
            paths |= {(meth, r.path) for r in router.routes for meth in r.methods}
    assert paths and {p for _, p in paths if re.search(r"send|claim|finish|run|simulate", p)} == set()
    assert {(m, p) for m, p in paths if "reminders" in p} == {("GET", "/appointments/{id}/reminders"), ("PUT", "/appointments/{id}/reminders")}


# ---- the API ----
def rem(client, id, who=A, query=""):
    return client.get(f"{API}/appointments/{id}/reminders{query}", headers=hdr(who))


def put(client, id, body, who=A):
    return client.put(f"{API}/appointments/{id}/reminders", json=body, headers=hdr(who))


def test_get_defaults_and_copy_text(client, fake):
    w = open_wo(client)
    ap = mk_ap(client, w)
    r = rem(client, ap["id"])
    assert r.status_code == 200
    body = r.json()
    assert set(body) == {"prefs", "items", "limit", "offset", "copy_text"}
    assert body["prefs"] == {"day_before": True, "hours_before": 3} and body["items"] == []
    assert body["copy_text"] is None  # still waiting for the customer
    tok = link(client, w)
    respond(client, tok, item(client, tok, ap["id"]), "confirm")
    t = rem(client, ap["id"]).json()["copy_text"]
    assert t.startswith("מה סיכמנו: ")
    assert "ביקור לעבודה" in t and re.search(r"\d\d\.\d\d\.\d{4} בשעה \d\d:\d\d", t)
    assert not [x for x in ("רחוב", "הרצל", "050-123-4567", "http", "₪") if x in t]  # no address, no customer phone, no link
    fake.tables["profiles"][0].update(business_name="אינסטלציה\n<b>דוד</b>", phone="052-111-2222")
    t = rem(client, ap["id"]).json()["copy_text"]
    assert "<" not in t and "אינסטלציה b דוד b" in t and "052-111-2222" in t
    fake.by_id("appointments", ap["id"])["starts_at"] = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    assert rem(client, ap["id"]).json()["copy_text"] is None  # only for a future appointment


def test_put_prefs_roundtrip_audit_and_validation(client, fake):
    w = open_wo(client)
    ap = mk_ap(client, w)
    assert put(client, ap["id"], {"day_before": False, "hours_before": 5}).json() == {"day_before": False, "hours_before": 5}
    assert put(client, ap["id"], {"day_before": True, "hours_before": None}).json() == {"day_before": True, "hours_before": None}
    assert put(client, ap["id"], {"day_before": True, "hours_before": 23}).status_code == 200 and put(client, ap["id"], {"day_before": True, "hours_before": 1}).status_code == 200
    assert rem(client, ap["id"]).json()["prefs"] == {"day_before": True, "hours_before": 1}
    assert len(fake.tables["appointment_reminder_prefs"]) == 1
    assert [a["action"] for a in fake.tables["audit_log"] if a["action"] == "appointment_reminder_prefs"] == ["appointment_reminder_prefs"] * 4
    for bad in ({"day_before": True, "hours_before": 0}, {"day_before": True, "hours_before": 24}, {"day_before": True, "hours_before": -1},
                {"day_before": True, "hours_before": 2.5}, {"day_before": True, "hours_before": "3"}, {"day_before": True, "hours_before": True},
                {"day_before": "true", "hours_before": 3}, {"day_before": 1, "hours_before": 3}, {"day_before": None, "hours_before": 3},
                {"day_before": True}, {"hours_before": 3}, {}, {"day_before": True, "hours_before": 3, "extra": 1}, {"day_before": True, "hours_before": 1e0}):
        err(put(client, ap["id"], bad), 422, "validation_error")
    err(client.put(f"{API}/appointments/{ap['id']}/reminders", content=b"[1]", headers={**hdr(), "Content-Type": "application/json"}), 422, "validation_error")
    err(client.put(f"{API}/appointments/not-a-uuid/reminders", json={"day_before": True, "hours_before": 3}, headers=hdr()), 422, "validation_error")
    assert rem(client, ap["id"]).json()["prefs"] == {"day_before": True, "hours_before": 1}


def test_isolation_auth_and_cancelled(client, fake):
    w = open_wo(client)
    ap = mk_ap(client, w)
    for r in (rem(client, ap["id"], B), put(client, ap["id"], {"day_before": False, "hours_before": 2}, B)):
        err(r, 404, "not_found")
    err(rem(client, "00000000-0000-4000-8000-000000000001"), 404, "not_found")
    err(put(client, "00000000-0000-4000-8000-000000000001", {"day_before": True, "hours_before": 3}), 404, "not_found")
    err(client.get(f"{API}/appointments/{ap['id']}/reminders"), 401, "unauthorized")
    err(client.put(f"{API}/appointments/{ap['id']}/reminders", json={"day_before": True, "hours_before": 3}), 401, "unauthorized")
    assert fake.tables["appointment_reminder_prefs"] == []
    r = post(client, f"/appointments/{ap['id']}/cancel", {"version": 1})
    assert r.status_code == 200
    err(put(client, ap["id"], {"day_before": True, "hours_before": 3}), 409, "invalid_state")
    body = rem(client, ap["id"]).json()
    assert body["copy_text"] is None and sorted(i["kind"] for i in body["items"]) == ["cancelled", "cancelled"]
    assert rem(client, ap["id"], B).status_code == 404


def test_the_prefs_race_between_two_first_writes(client, fake):
    w = open_wo(client)
    ap = mk_ap(client, w)
    fired = []

    def other_writer(table, params):  # another request inserted the row between our update and our insert
        if table == "appointment_reminder_prefs" and not fired:
            fired.append(1)
            fake.tables[table].append({"appointment_id": ap["id"], "owner_id": A, "work_order_id": w["id"], "day_before": True, "hours_before": 3,
                                       "updated_at": "2026-01-01T00:00:00+00:00"})

    fake.before_patch = other_writer
    r = put(client, ap["id"], {"day_before": False, "hours_before": 7})
    assert r.status_code == 200 and r.json() == {"day_before": False, "hours_before": 7}
    assert len(fake.tables["appointment_reminder_prefs"]) == 1 and fake.tables["appointment_reminder_prefs"][0]["hours_before"] == 7


def test_paging_is_bounded(client, fake):
    w = open_wo(client)
    ap = mk_ap(client, w)
    tok = link(client, w)
    respond(client, tok, item(client, tok, ap["id"]), "confirm")
    assert len(rem(client, ap["id"], query="?limit=100").json()["items"]) == 11  # incl. the customer's calendar e-mail
    assert len(rem(client, ap["id"], query="?limit=3").json()["items"]) == 3
    assert len(rem(client, ap["id"], query="?limit=3&offset=10").json()["items"]) == 1
    for q in ("?limit=101", "?limit=0", "?offset=-1", "?limit=x"):
        err(rem(client, ap["id"], query=q), 422, "validation_error")
    assert len(rem(client, ap["id"]).json()["items"]) <= 50


def test_items_expose_no_personal_data(client, fake):
    w = open_wo(client)
    ap = mk_ap(client, w)
    tok = link(client, w)
    respond(client, tok, item(client, tok, ap["id"]), "confirm")
    body = rem(client, ap["id"]).json()
    assert all(set(i) == {"audience", "channel", "kind", "send_at", "status", "simulated", "error_code"} for i in body["items"])
    raw = rem(client, ap["id"]).text
    assert not [x for x in ("050-123-4567", "דנה", "הרצל", SECRET_VALUE) if x in raw.replace(body["copy_text"] or "", "")]


def test_upstream_failures_are_502_not_500(client, fake):
    w = open_wo(client)
    ap = mk_ap(client, w)
    fake.fail, fake.fail_table = "down", "reminders"
    err(rem(client, ap["id"]), 502, "upstream_error")
    fake.fail_table = "appointment_reminder_prefs"
    err(put(client, ap["id"], {"day_before": True, "hours_before": 3}), 502, "upstream_error")


def test_the_service_role_cannot_touch_the_queue_tables(fake):
    from tests.fake_supabase import SECRET, URL

    async def go(method, table):
        async with httpx.AsyncClient(transport=fake.transport()) as http:
            return await http.request(method, f"{URL}/rest/v1/{table}", headers={"apikey": SECRET}, json={} if method != "GET" else None)

    for table in ("reminders", "appointment_reminder_prefs"):
        for m in ("GET", "POST", "PATCH"):
            assert asyncio.run(go(m, table)).status_code == 403, (m, table)


def test_shared_reminder_story_offline(client, fake):
    def check(r, status, step):
        assert r.status_code == status, f"{step}: expected {status}, got {r.status_code}"
        return r.json() if r.content and r.headers.get("content-type", "").startswith("application/json") else None

    def send():
        return run(fake, SimulatedSender())

    w = open_wo(client)
    reminder_story(client, hdr(), hdr(B), w["id"], check, send)
    assert all(r["simulated"] for r in fake.tables["reminders"] if r["status"] == "sent")


def test_run_once_stops_only_after_two_empty_batches(client, fake):
    assert run(fake, SimulatedSender()) == Counter()
    assert len([e for e in fake.log if e[1] == "rpc/claim_reminders"]) == 2


def test_the_approval_event_mirrors_the_database_text(client, fake):
    from tests.helpers import decide, mk, submit, view
    w = open_wo(client)
    ch = submit(client, "changes", mk(client, w, "changes", additional_amount="100.00", description="תוספת צנרת"))
    tok = link(client, w)
    it = next(i for i in view(client, tok)["changes"] if i["id"] == ch["id"])
    assert decide(client, tok, "change_request", it).status_code == 200
    ev = [e for e in fake.tables["work_events"] if e["event_type"] == "approval"]
    assert [e["description"] for e in ev] == ["הלקוח אישר: תוספת צנרת (סכום 100.00)"]
