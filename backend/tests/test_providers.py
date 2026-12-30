"""Real sending (services/providers.py) against fake transports: every outcome, the gate (allowlist, caps, removal, channel off), the SMS
length, the e-mail's safety and the removal route. No test reaches a real provider."""
import asyncio
import hashlib
import hmac
import json
import logging
import re
from collections import Counter
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID

import httpx
import pytest

from app.services import messaging, reminders
from app.services.messaging import get_sender
from app.services.providers import email_html
from app.services.push import notify_owner
from app.services.reminders import build_text, clean, run_once, sms_text
from app.services.supabase import SupabaseFactory
from tests.conftest import A, SECRET_VALUE, settings
from tests.helpers import link, open_wo
from tests.test_appointments import item, mk_ap, respond
from tests.test_reminders import ROW, changed, rows

SMS = {"textme_username": "user-x", "textme_token": "TEXTME-TOKEN-VALUE", "textme_source": "Sikamnoo"}
MAIL = {"resend_api_key": "RESEND-KEY-VALUE", "email_from": "Ma <no-reply@example.test>"}
HASH_KEY = "HASH-KEY-VALUE-" + "k" * 32
BASE = "https://ma-sikamnoo.example.test/pages"
CUSTOMER_MAIL, PRO_MAIL, PRO_PHONE = "customer@example.test", "pro@example.test", "052-000-0000"
OK = {"status": 0, "message": "SMS will be sent", "shipment_id": "777"}


def cfg(**kw):
    return settings(**{"messaging": "live", "portal_base_url": BASE, "messaging_open": True, "message_hash_key": HASH_KEY, **SMS, **MAIL, **kw})


class Net:
    """The provider side: `answers` is a list per kind ('sms', 'dlr', 'email'); each entry is (status, body) or an exception."""

    def __init__(self, sms=(), dlr=(), email=()):
        self.answers, self.seen = {"sms": list(sms), "dlr": list(dlr), "email": list(email)}, []

    def handle(self, req):
        body = json.loads(req.content)
        kind = "email" if req.url.host == "api.resend.com" else next(iter(body))
        self.seen.append((kind, str(req.url), dict(req.headers), body))
        default = {"sms": (200, OK), "dlr": (200, {"status": 0, "transactions": []}), "email": (200, {"id": "em-1"})}[kind]
        a = self.answers[kind].pop(0) if self.answers[kind] else default
        if isinstance(a, type) and issubclass(a, Exception):
            raise a("boom +972501234567", request=req)
        status, out = a
        return httpx.Response(status, content=out) if isinstance(out, bytes) else httpx.Response(status, json=out, headers={"Location": "https://evil.test/"})

    def of(self, kind):
        return [s for s in self.seen if s[0] == kind]


def send(net, channel="sms", to="050-123-4567", text="טקסט", ref="ref-1", link_=None, **kw):
    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(net.handle)) as http:
            return await get_sender("live", cfg(**kw), http).send(channel, to, text, ref, link_)
    return asyncio.run(go())


def test_a_successful_sms_carries_our_id_and_the_documented_shape():
    net = Net()
    assert send(net) == messaging.sent("777")
    [(_, url, headers, body)] = net.seen
    assert url == "https://my.textme.co.il/api" and headers["authorization"] == "Bearer TEXTME-TOKEN-VALUE"
    assert body == {"sms": {"user": {"username": "user-x"}, "source": "Sikamnoo", "message": "טקסט",
                            "destinations": {"phone": [{"$": {"id": "ref-1"}, "_": "0501234567"}]}}}


@pytest.mark.parametrize("answer,outcome,code,looked_up", [
    ((200, {"status": 4, "message": "Not enough credit"}), "failed", "textme_4", False),
    ((200, {"status": 515}), "failed", "textme_515", False),
    ((200, {"status": "3"}), "failed", "textme_3", False),
    ((400, {}), "failed", "http_400", False),
    ((429, {}), "retry", "rate_limited", False),
    (httpx.ConnectError, "retry", "unreachable", False),
    (httpx.ConnectTimeout, "retry", "unreachable", False),
    ((200, {"status": 999}), "unknown", "textme_999", True),
    (httpx.ReadTimeout, "unknown", "network", True),
    (httpx.RemoteProtocolError, "unknown", "network", True),
    ((500, {}), "unknown", "http_500", True),
    ((302, {}), "unknown", "http_302", True),
    ((408, {}), "unknown", "http_408", True),
    ((200, b"<html>not json"), "unknown", "bad_response", True),
    ((200, b"[1]"), "unknown", "bad_response", True),
    ((200, {"message": "no status"}), "unknown", "bad_response", True),
    ((200, b"x" * 70_000), "unknown", "network", True),
])
def test_sms_outcomes(answer, outcome, code, looked_up):
    net = Net(sms=[answer])
    r = send(net)
    assert (r.outcome, r.code) == (outcome, code)
    assert len(net.of("sms")) == 1, "never sent twice"
    assert len(net.of("dlr")) == (1 if looked_up else 0)
    assert not [s for s in net.seen if "evil.test" in s[1]], "a redirect is not followed"


@pytest.mark.parametrize("record,outcome,code", [
    ({"external_id": "ref-1", "status": "102", "shipment_id": "55"}, "sent", None),
    ({"external_id": "ref-1", "status": "-1", "shipment_id": "55"}, "sent", None),
    ({"external_id": "ref-1", "status": "108"}, "failed", "dlr_108"),
    ({"external_id": "someone-else", "status": "102"}, "unknown", "network"),
])
def test_the_delivery_report_settles_an_unknown_sms(record, outcome, code):
    net = Net(sms=[httpx.ReadTimeout], dlr=[(200, {"status": 0, "transactions": [record]})])
    r = send(net)
    assert (r.outcome, r.code) == (outcome, code)
    q = net.of("dlr")[0][3]["dlr"]
    assert q["transactions"] == {"external_id": ["ref-1"]} and re.fullmatch(r"\d\d/\d\d/\d\d \d\d:\d\d", q["from"]) and q["to"]


@pytest.mark.parametrize("bad", [httpx.ReadTimeout, (500, {}), (200, {"status": 2}), (200, {"status": 0, "transactions": None}), (200, b"junk")])
def test_a_failed_lookup_leaves_it_unknown(bad):
    r = send(Net(sms=[httpx.ReadTimeout], dlr=[bad]))
    assert (r.outcome, r.code) == ("unknown", "network")


def test_a_successful_email():
    net, stop = Net(), f"{BASE}/stop.html#{'t' * 22}"
    assert send(net, "email", "Customer@Example.test", 'שלום <b>"x"</b>\nשורה', "ref-9", stop) == messaging.sent("em-1")
    [(_, url, headers, body)] = net.seen
    assert url == "https://api.resend.com/emails" and headers["idempotency-key"] == "reminder-ref-9"
    assert headers["authorization"] == "Bearer RESEND-KEY-VALUE" and body["to"] == ["customer@example.test"]
    assert body["headers"] == {"List-Unsubscribe": f"<{stop}>"} and stop in body["text"]
    assert 'lang="he" dir="rtl"' in body["html"] and "&lt;b&gt;&quot;x&quot;&lt;/b&gt;" in body["html"] and "<b>" not in body["html"]
    assert f'<a href="{stop}">' in body["html"] and "<img" not in body["html"]
    assert "List-Unsubscribe" not in json.dumps(Net().seen) and "<a " not in email_html("x", None)


@pytest.mark.parametrize("answer,outcome,code", [
    ((422, {"name": "validation_error"}), "failed", "http_422"),
    ((403, {}), "failed", "http_403"),
    ((429, {"name": "rate_limit_exceeded"}), "retry", "rate_limited"),
    ((409, {"name": "concurrent_idempotent_requests"}), "retry", "in_progress"),
    ((409, {"name": "invalid_idempotent_request"}), "unknown", "http_409"),
    (httpx.ConnectError, "retry", "unreachable"),
    (httpx.ReadTimeout, "unknown", "network"),
    ((500, {}), "unknown", "http_500"),
    ((301, {}), "unknown", "http_301"),
    ((200, {}), "unknown", "bad_response"),
    ((200, b"junk"), "unknown", "bad_response"),
    ((200, b"x" * 70_000), "unknown", "network"),
])
def test_email_outcomes(answer, outcome, code):
    net = Net(email=[answer])
    r = send(net, "email", CUSTOMER_MAIL)
    assert (r.outcome, r.code) == (outcome, code) and len(net.seen) == 1


def test_channel_off_allowlist_and_bad_destinations_never_reach_the_network():
    net = Net()
    assert send(net, "email", CUSTOMER_MAIL, resend_api_key="", email_from="") == messaging.skipped("channel_off")
    assert send(net, "sms", textme_username="", textme_token="", textme_source="") == messaging.skipped("channel_off")
    closed = {"messaging_open": False, "messaging_allowlist": " 052-999-9999 , Test@Example.test"}
    assert send(net, "sms", **closed) == messaging.skipped("not_allowed")
    assert send(net, "email", CUSTOMER_MAIL, **closed) == messaging.skipped("not_allowed")
    assert send(net, "sms", "03-1234567").code == "invalid_phone" and send(net, "email", "a@b.co,c@d.co").code == "invalid_email"
    assert net.seen == []
    assert send(net, "sms", "+972529999999", **closed).outcome == "sent" and send(net, "email", "test@example.test", **closed).outcome == "sent"


@pytest.mark.parametrize("kw,names", [
    ({"textme_token": ""}, "TEXTME_TOKEN"),
    ({"textme_username": "", "textme_source": ""}, "TEXTME_USERNAME, TEXTME_SOURCE"),
    ({"email_from": ""}, "EMAIL_FROM"),
    ({"resend_api_key": ""}, "RESEND_API_KEY"),
    ({"textme_source": "a source too long"}, "TEXTME_SOURCE"),
    ({"email_from": "not an address"}, "EMAIL_FROM"),
    ({"messaging_open": False}, "MESSAGING_ALLOWLIST"),
    ({"messaging_open": False, "messaging_allowlist": " , "}, "MESSAGING_ALLOWLIST"),
    ({"messaging_allowlist": "03-1234567"}, "MESSAGING_ALLOWLIST"),
    ({"portal_base_url": ""}, "PORTAL_BASE_URL"),
    ({"portal_base_url": "https://" + "a" * 90 + ".test"}, "PORTAL_BASE_URL"),
])
def test_partial_or_bad_settings_refuse_to_start_naming_only_the_setting(kw, names):
    with pytest.raises(RuntimeError, match=names) as e:
        get_sender("live", cfg(**kw))
    assert not [v for v in (*SMS.values(), *MAIL.values(), "03-1234567", "not an address", "too long") if v in str(e.value)]


# ---- security review 30.12 ----
@pytest.mark.parametrize("key", ["", "short" * 6])
def test_b1_live_needs_its_own_hash_key(key):
    with pytest.raises(RuntimeError, match="MESSAGE_HASH_KEY") as e:
        get_sender("live", cfg(message_hash_key=key))
    assert key == "" or key not in str(e.value)


def test_b1_destination_hashes_are_keyed_and_removal_works_without_the_key(client, fake):
    moved_with_contacts(client, fake)
    net = Net()
    live(fake, net)
    plain = {hashlib.sha256(v.encode()).hexdigest() for v in ("sms:+972501234567", f"email:{CUSTOMER_MAIL}")}
    stored = {d for _, d in fake.unsubscribe_tokens.values()}
    assert len(stored) == 2 and not stored & plain
    assert stored == {hmac.new(HASH_KEY.encode(), f"dest:{c}:{d}".encode(), hashlib.sha256).hexdigest()
                      for c, d in (("sms", "+972501234567"), ("email", CUSTOMER_MAIL))}
    assert client.post("/api/v1/unsubscribe", json={"token": token_of(net)}).json() == {"result": "done"}  # the web app has no key


def test_b1_old_tokens_are_deleted_by_the_run(fake):
    live(fake, Net())
    assert any(entry[1] == "rpc/message_housekeeping" for entry in fake.log)


def test_b2_a_professional_gets_no_sms_live(client, fake):
    w = open_wo(client)
    tok = link(client, w)
    ap = mk_ap(client, w)
    respond(client, tok, item(client, tok, ap["id"]), "confirm")
    contacts(fake)
    for r in fake.tables["reminders"]:
        r["send_at"] = "2020-01-01T00:00:00+00:00" if r["kind"] != "response" else r["send_at"]
    net = Net()
    live(fake, net)
    assert not [s for s in net.of("sms") if s[3]["sms"]["destinations"]["phone"][0]["_"] == "0520000000"]
    pro_sms = rows(fake, audience="professional", channel="sms")
    assert pro_sms and {(r["status"], r["error_code"]) for r in pro_sms if r["status"] != "pending"} <= {("skipped", "phone_unverified")}
    assert [s for s in net.of("email") if s[3]["to"] == [PRO_MAIL]]


def test_b3_a_refused_message_uses_up_no_counter(client, fake):
    moved_with_contacts(client, fake)
    live(fake, Net(), messaging_global_cap=0)
    assert not [k for k, n in fake.usage.items() if k.startswith("msg:") and n]


def test_b3_owner_cap_is_asked_before_the_destination_cap(client, fake, monkeypatch):
    moved_with_contacts(client, fake)
    monkeypatch.setitem(reminders.CAPS, "p_per_destination", 0)
    live(fake, Net(), messaging_owner_cap=0)
    assert {(r["status"], r["error_code"], r["attempts"]) for r in rows(fake, kind="changed", audience="customer")} == {("pending", "cap_owner", 0)}


def test_b3_default_caps_and_their_settings(monkeypatch):
    from app.core.config import Settings
    assert (cfg().messaging_owner_cap, cfg().messaging_global_cap) == (60, 300)
    for k, v in {"SUPABASE_URL": "https://p.supabase.test", "SUPABASE_PUBLISHABLE_KEY": "d", "MESSAGING_OWNER_DAILY_CAP": "7", "MESSAGING_GLOBAL_DAILY_CAP": "9"}.items():
        monkeypatch.setenv(k, v)
    s = Settings.from_env()
    assert (s.messaging_owner_cap, s.messaging_global_cap) == (7, 9)
    monkeypatch.setenv("MESSAGING_GLOBAL_DAILY_CAP", "0")
    with pytest.raises(RuntimeError, match="MESSAGING_GLOBAL_DAILY_CAP"):
        Settings.from_env()


def test_b3_the_global_cap_is_loud_and_the_message_waits_for_tomorrow(client, fake, caplog_all):
    moved_with_contacts(client, fake)
    net = Net()
    n = live(fake, net, messaging_global_cap=0)
    assert net.seen == [] and n["cap_global"] == 2
    assert [r for r in caplog_all.records if r.levelno == logging.ERROR and "global daily cap" in r.getMessage()]
    later = rows(fake, kind="changed", audience="customer")
    assert {(r["status"], r["error_code"], r["attempts"]) for r in later} == {("pending", "cap_global", 0)}
    assert all(r["send_at"] > r["created_at"] for r in later)


@pytest.mark.parametrize("change", ["version", "cancelled", "anonymised"])
def test_b4_the_gate_rechecks_what_changed_since_the_claim(client, fake, monkeypatch, change):
    w, ap = moved_with_contacts(client, fake)
    real = fake.claim_reminders

    def claim_then_change(limit):
        out = real(limit)
        a = fake.by_id("appointments", ap["id"])
        if change == "version":
            a["version"] += 1
        elif change == "cancelled":
            a["status"] = "cancelled"
        else:
            fake.tables["customers"][0].update(full_name="לקוח שנמחק", phone="-", email=None, address="-")
        return out

    monkeypatch.setattr(fake, "claim_reminders", claim_then_change)
    net = Net()
    live(fake, net)
    assert net.seen == [] and codes(fake) == [("email", "skipped", "stale"), ("sms", "skipped", "stale")]


def test_b4_live_claims_ten_at_a_time(fake):
    live(fake, Net())
    assert {e[3]["p_limit"] for e in fake.log if e[1] == "rpc/claim_reminders"} == {10}


@pytest.mark.parametrize("name", ["חייגו 0501234567", "חייגו 050-123 45.67", "חייגו ٠٥٠١٢٣٤٥٦٧", "חייגו ０５０１２３４５６７", "05\u200b0 1-2-3-4",
                                  "evil。example", "evil．example", "evil｡example", "evil․example", "evil·example", "אתר.קום"])
def test_b5_names_carry_no_numbers_or_dots_live(client, fake, name):
    moved_with_contacts(client, fake)
    fake.tables["customers"][0]["full_name"] = name
    fake.tables["profiles"][0].update(business_name=name, full_name=name)
    net = Net()
    live(fake, net)
    texts = [net.of("sms")[0][3]["sms"]["message"], net.of("email")[0][3]["text"]]
    for t in texts:
        t = re.split("\n(?:טלפון|להסרה|להפסקת)", t)[0]  # the phone line and the link are ours
        t = re.sub(r"\d\d\.\d\d\.\d{4} בשעה \d\d:\d\d", "", t)  # and the date
        assert not re.search(r"\d(?:[\W_]*\d){4}", t), t
        assert not re.search("\\S[.。．｡․·]\\S", t), t


@pytest.mark.parametrize("name", ["מוסך 24", "אבי ובניו 1988", "דוד 24/7", "י. כהן ושות'"])
def test_b5_ordinary_business_names_survive(client, fake, name):
    moved_with_contacts(client, fake)
    fake.tables["profiles"][0].update(business_name=name, full_name="דוד")
    net = Net()
    live(fake, net, portal_base_url="https://a.test/p")
    assert clean(name) in net.of("email")[0][3]["text"]


def test_b6_the_reason_the_professional_sees_is_neutral(client, fake):
    moved_with_contacts(client, fake)
    net = Net()
    live(fake, net)
    client.post("/api/v1/unsubscribe", json={"token": token_of(net)})
    for row in rows(fake, kind="changed", audience="customer"):
        row.update(status="pending")
    live(fake, Net())
    assert [r["error_code"] for r in rows(fake, kind="changed", audience="customer", channel="sms")] == ["blocked"]
    pages = Path(__file__).parents[2] / "frontend"
    assert "מכל בעלי המקצוע" in (pages / "pages" / "stop.html").read_text(encoding="utf-8")
    js = (pages / "js" / "appointments.js").read_text(encoding="utf-8")
    assert 'blocked: "אי אפשר לשלוח ללקוח הזה הודעות"' in js and "ביקש להפסיק" not in js
    assert "TextMe" in (pages / "pages" / "privacy.html").read_text(encoding="utf-8") and "Resend" in (pages / "pages" / "privacy.html").read_text(encoding="utf-8")


def test_settings_come_from_the_environment(monkeypatch):
    from app.core.config import Settings
    env = {"SUPABASE_URL": "https://p.supabase.test", "SUPABASE_PUBLISHABLE_KEY": "d", "MESSAGING": "LIVE", "MESSAGING_OPEN": "TRUE",
           "TEXTME_USERNAME": "u", "TEXTME_TOKEN": " zzz9 ", "TEXTME_SOURCE": "S", "RESEND_API_KEY": "k", "EMAIL_FROM": "a@b.co", "MESSAGING_ALLOWLIST": "a@b.co"}
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    s = Settings.from_env()
    assert (s.messaging, s.messaging_open, s.textme_token, s.email_from) == ("live", True, "zzz9", "a@b.co")
    assert "zzz9" not in repr(s) and "messaging_allowlist" not in repr(s)
    monkeypatch.setenv("MESSAGING_OPEN", "yes")
    assert Settings.from_env().messaging_open is False


# ---- the SMS fits one message ----
LONG = {**ROW, "business_name": "אינסטלציה וחימום " * 5, "professional_name": "בנימין-אלכסנדר " * 5, "customer_name": "מרים-אסתר " * 9,
        "professional_phone": "+972 52 123 4567 (000)"}
STOP = "https://" + "a" * 65 + ".example.test/pages/stop.html#" + "t" * 22


@pytest.mark.parametrize("audience,kind,status", [("customer", k, s) for k, s in (("day_before", "confirmed"), ("hours_before", "confirmed"),
                                                   ("changed", "confirmed"), ("changed", "proposed"), ("cancelled", "cancelled"))])
@pytest.mark.parametrize("apt", ["work", "diagnosis"])
def test_every_customer_sms_fits_with_the_longest_names_and_link(audience, kind, status, apt):
    for row in (LONG, ROW):
        t = sms_text({**row, "audience": audience, "kind": kind, "appointment_status": status, "appointment_kind": apt}, STOP)
        assert len(t) <= 201, (len(t), t)
        assert "16.06.2027 בשעה 10:00" in t and t.endswith("\nלהסרה: " + STOP) and t.startswith("מה סיכמנו: ")
    short = sms_text(ROW, f"{BASE}/stop.html#{'t' * 22}")
    assert "אינסטלציה דוד" in short and len(short) <= 201
    assert sms_text(ROW) == build_text(ROW)  # nothing to fit


def test_hostile_names_stay_plain_text_in_sms_and_email():
    evil = "דוד\u202e\r\n<a href=//evil.test>x</a>\u2066 http://evil.test"
    row = {**ROW, "business_name": evil, "customer_name": evil}
    for t in (sms_text(row, STOP), build_text(row)):
        assert not re.search("[\u200e\u200f\u202a-\u202e\u2066-\u2069<>]", t) and "evil.test" not in t
    assert "<a " not in email_html(build_text(row), None)


# ---- through the queue ----
def live(fake, net, **kw):
    async def go():
        async with httpx.AsyncClient(transport=fake.transport()) as db, httpx.AsyncClient(transport=httpx.MockTransport(net.handle)) as http:
            s = cfg(**kw)
            return await run_once(SupabaseFactory(db, s), get_sender("live", s, http))
    return asyncio.run(go())


def contacts(fake):
    for c in fake.tables["customers"]:
        c["email"] = CUSTOMER_MAIL
    fake.tables["profiles"][0]["phone"] = PRO_PHONE
    fake.auth_emails[A] = PRO_MAIL


def moved_with_contacts(client, fake):
    w, ap = changed(client)
    contacts(fake)
    return w, ap


def codes(fake, **match):
    return sorted((r["channel"], r["status"], r["error_code"]) for r in rows(fake, kind="changed", audience="customer", **match))


def token_of(net):
    return net.of("sms")[0][3]["sms"]["message"].rsplit("#", 1)[1]


def test_a_live_run_sends_and_each_customer_message_carries_a_removal_link(client, fake, caplog_all):
    moved_with_contacts(client, fake)
    net = Net()
    n = live(fake, net)
    assert n["sent"] == 2 and codes(fake) == [("email", "sent", None), ("sms", "sent", None)]
    token = token_of(net)
    assert re.fullmatch(r"[A-Za-z0-9_-]{22}", token) and net.of("email")[0][3]["headers"]["List-Unsubscribe"].startswith(f"<{BASE}/stop.html#")
    assert hashlib.sha256(token.encode()).hexdigest() in fake.unsubscribe_tokens and token not in json.dumps(fake.tables, default=str)
    assert all(r["provider_message_id"] and not r["simulated"] for r in rows(fake, status="sent"))
    log = caplog_all.text
    assert not [x for x in ("0501234567", "972501234567", CUSTOMER_MAIL, token, "דנה", "מה סיכמנו", "TEXTME-TOKEN", "RESEND-KEY", SECRET_VALUE) if x in log]


def test_only_listed_destinations_until_the_gate_is_opened(client, fake):
    moved_with_contacts(client, fake)
    net = Net()
    live(fake, net, messaging_open=False, messaging_allowlist=CUSTOMER_MAIL)
    assert codes(fake) == [("email", "sent", None), ("sms", "skipped", "not_allowed")] and net.of("sms") == []


def test_an_off_channel_is_skipped_never_marked_sent_or_simulated(client, fake):
    moved_with_contacts(client, fake)
    net = Net()
    live(fake, net, resend_api_key="", email_from="")
    assert codes(fake) == [("email", "skipped", "channel_off"), ("sms", "sent", None)]
    assert not any(r["simulated"] for r in rows(fake, error_code="channel_off"))


@pytest.mark.parametrize("cap,code", [("p_per_appointment", "cap_appointment"), ("p_per_destination", "cap_destination")])
def test_over_a_cap_is_skipped_for_good(client, fake, monkeypatch, cap, code):
    moved_with_contacts(client, fake)
    monkeypatch.setitem(reminders.CAPS, cap, 0)
    net = Net()
    n = live(fake, net)
    assert net.seen == [] and n["sent"] == 0 and codes(fake) == [("email", "skipped", code), ("sms", "skipped", code)]
    assert live(fake, net) == Counter()  # not queued again


def test_the_gate_being_unreachable_means_not_sent_and_tried_later(client, fake, monkeypatch):
    moved_with_contacts(client, fake)
    real = fake.rpc
    monkeypatch.setattr(fake, "rpc", lambda fn, *a, **k: httpx.Response(500, json={}) if fn == "message_gate" else real(fn, *a, **k))
    net = Net()
    live(fake, net)
    assert net.seen == [] and codes(fake) == [("email", "pending", "gate_unavailable"), ("sms", "pending", "gate_unavailable")]


def test_a_lost_result_is_never_sent_again(client, fake, monkeypatch):
    moved_with_contacts(client, fake)
    real = fake.rpc
    monkeypatch.setattr(fake, "rpc", lambda fn, *a, **k: httpx.Response(500, json={}) if fn == "finish_reminder" else real(fn, *a, **k))
    net = Net()
    assert live(fake, net)["finish_errors"] >= 2
    assert live(fake, net) == Counter() and len(net.of("sms")) == 1 and len(net.of("email")) == 1


def test_removal_stops_that_channel_only_and_says_nothing_about_whose_it_was(client, fake):
    w, ap = moved_with_contacts(client, fake)
    net = Net()
    live(fake, net)
    token = token_of(net)
    stop = lambda t: client.post("/api/v1/unsubscribe", json={"token": t})
    for bad in ("x" * 22, "0501234567"):
        r = stop(bad)
        assert r.status_code in (404, 422) and fake.optouts == set()
    assert client.get(f"/api/v1/unsubscribe?token={token}").status_code == 405 and fake.optouts == set()  # a GET never removes
    r = stop(token)
    assert r.status_code == 200 and r.json() == {"result": "done"}  # nothing about the number
    assert stop(token).json() == {"result": "already"} and len(fake.optouts) == 1
    for row in rows(fake, kind="changed", audience="customer"):
        row.update(status="pending")
    net2 = Net()
    live(fake, net2)
    assert net2.of("sms") == [] and len(net2.of("email")) == 1
    assert codes(fake) == [("email", "sent", None), ("sms", "skipped", "blocked")]


def test_the_removal_route_is_rate_limited(make_client):
    c = make_client(portal_rate_limit_per_minute=2)
    assert [c.post("/api/v1/unsubscribe", json={"token": "x" * 22}).status_code for _ in range(3)] == [404, 404, 429]


def answered(client, fake):
    w = open_wo(client)
    tok = link(client, w)
    ap = mk_ap(client, w)
    respond(client, tok, item(client, tok, ap["id"]), "confirm")
    contacts(fake)
    return w


def response_rows(fake):
    return sorted((r["channel"], r["status"], r["error_code"]) for r in rows(fake, kind="response"))


def test_an_answer_reaches_the_professional_by_email_only(client, fake):
    answered(client, fake)
    net = Net()
    live(fake, net)
    assert response_rows(fake) == [("email", "sent", None), ("sms", "skipped", "phone_unverified")]
    invite, body = sorted((b for *_, b in net.of("email")), key=lambda b: b["to"] == [PRO_MAIL])  # the customer's calendar e-mail, and the professional's
    assert body["to"] == [PRO_MAIL] and "headers" not in body and "stop.html" not in body["html"] and "attachments" not in body
    assert invite["to"] == [CUSTOMER_MAIL] and invite["attachments"][0]["filename"] == "appointment.ics"


@pytest.mark.parametrize("status,delivered", [(201, True), (410, False), (0, False)])
def test_a_delivered_push_replaces_the_email(client, fake, status, delivered):
    w = answered(client, fake)
    fake.tables["push_subscriptions"].append({"id": "00000000-0000-4000-8000-0000000000aa", "owner_id": A, "endpoint": "e", "disabled_at": None,
                                              "created_at": "2026-01-01T00:00:00+00:00", "p256dh": "p", "auth": "a"})
    next(p for p in fake.tables["profiles"] if p["id"] == A)["notifications"] = True  # chosen in settings

    async def answer(sub, payload):
        return status

    async def go():
        async with httpx.AsyncClient(transport=fake.transport()) as db:
            state = SimpleNamespace(push=SimpleNamespace(enabled=True, send=answer), sb=SupabaseFactory(db, settings()))
            await notify_owner(state, UUID(A), UUID(w["id"]), "confirm")

    asyncio.run(go())
    want = ("skipped", "push_delivered") if delivered else ("pending", None)
    assert response_rows(fake) == [("email", *want), ("sms", *want)]


# ---- second review ----
@pytest.mark.parametrize("name", ["050    111    2222", "050 \u05d0 111 \u05d1 2222", "050 - - - - 111 x 2222", "050\u05d0111\u05d12222", "*6050", "\uff0a 6050"])
def test_n1_spread_out_numbers_and_star_codes_are_removed(name):
    out = reminders.live_name(f"\u05d3\u05d5\u05d3 {name}")
    assert len(re.findall(r"\d", out)) == 0 and "\u05d3\u05d5\u05d3" in out


@pytest.mark.parametrize("name", ["\u05de\u05d5\u05e1\u05da 24", "\u05d3\u05d5\u05d3 24/7", "\u05e7\u05d5\u05de\u05d4 3 \u05d3\u05d9\u05e8\u05d4 12"])
def test_n1_short_numbers_stay(name):
    assert reminders.live_name(name) == name


def test_n1_the_unverified_phone_line_is_left_out_of_live_customer_messages(client, fake):
    moved_with_contacts(client, fake)
    net = Net()
    live(fake, net)
    for text in (net.of("sms")[0][3]["sms"]["message"], net.of("email")[0][3]["text"]):
        assert PRO_PHONE not in text and "\u05d8\u05dc\u05e4\u05d5\u05df:" not in text and "stop.html#" in text


def test_n2_another_hash_key_sends_nothing(client, fake, caplog_all):
    moved_with_contacts(client, fake)
    live(fake, Net())  # first live use: the fingerprint is kept
    assert fake.key_fingerprint and HASH_KEY not in fake.key_fingerprint
    for r in fake.tables["reminders"]:
        r.update(status="pending", send_at="2020-01-01T00:00:00+00:00")
    net = Net()
    n = live(fake, net, message_hash_key="other-" + "z" * 32)
    assert n["key_mismatch"] == 1 and net.seen == [] and {r["status"] for r in fake.tables["reminders"]} == {"pending"}
    assert [r for r in caplog_all.records if r.levelno == logging.ERROR and "MESSAGE_HASH_KEY" in r.getMessage()]


def test_n2_a_mismatch_ends_the_job_with_an_error(monkeypatch):
    import run_reminders

    async def mismatch(factory, sender):
        return Counter(key_mismatch=1)
    monkeypatch.setattr(run_reminders, "run_once", mismatch)
    assert asyncio.run(run_reminders.run(cfg())) == 1
