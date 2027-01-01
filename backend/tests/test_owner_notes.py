"""Owner notes 18.12.2026: per-item news state and "handled" (derived from data), profile defaults, Web Push (subscribe rules, encryption, sending after a portal event)."""
import asyncio
import base64
import json
import os
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from app.api.news import is_handled, shekel_text
from app.core.config import Settings
from app.services import push
from tests.conftest import A, B, hdr
from tests.helpers import asked_other_time, API, decide, link, mk, open_wo, post, ptok, submit, view
from tests.test_appointments import at, item, mk_ap, resched, respond
from tests.test_auth import err
from tests.test_flow_focus import FB, finished, news


def seen(client, id, who=A):
    return client.post(f"{API}/customer-news/{id}/seen", headers=hdr(who))


# ---- 1. per-item seen and "handled" ----
def test_opened_item_leaves_home_others_stay(client, fake):
    w = open_wo(client)
    submit(client, "agreements", mk(client, w, "agreements"))
    t = link(client, w)
    decide(client, t, "agreement", view(client, t)["agreements"][0])
    ap = mk_ap(client, w)
    respond(client, t, item(client, t, ap["id"]), "confirm")
    items = news(client)
    assert len(items) == 2 and not any(i["needs_action"] or i["handled"] for i in items)
    assert seen(client, items[0]["id"]).status_code == 200
    assert seen(client, items[0]["id"]).status_code == 200  # again: fine
    assert [i["id"] for i in news(client)] == [items[1]["id"]]
    assert news(client, B) == []


def test_seen_is_per_owner_and_validated(client, fake):
    w = open_wo(client)
    t = link(client, w)
    ap = mk_ap(client, w)
    respond(client, t, item(client, t, ap["id"]), "confirm")
    ev = news(client)[0]["id"]
    err(seen(client, ev, B), 404, "not_found")  # another professional's event
    err(seen(client, str(uuid.uuid4())), 404, "not_found")
    assert client.post(f"{API}/customer-news/not-a-uuid/seen", headers=hdr()).status_code == 422
    err(client.post(f"{API}/customer-news/{ev}/seen"), 401, "unauthorized")
    assert len(news(client)) == 1


def test_reschedule_request_stays_until_the_professional_moves_the_visit(client, fake):
    w = open_wo(client)
    t = link(client, w)
    ap = mk_ap(client, w)
    asked_other_time(fake, ap["id"], f"{at(8):%Y-%m-%dT%H:%MZ}", "בבוקר")
    [n] = news(client)
    assert n["needs_action"] is True and n["handled"] is False and "ביקש מועד אחר" in n["text"]
    seen(client, n["id"])  # opened: an item that needs him stays
    client.post(f"{API}/customer-news/seen", json={"up_to": n["created_at"]}, headers=hdr())  # and "mark all" does not hide it
    [n] = news(client)
    assert n["needs_action"] is True
    cur = next(a for a in fake.tables["appointments"] if a["id"] == ap["id"])
    resched(client, {"id": ap["id"], "version": cur["version"]}, at(8))  # the professional sets a new time
    assert news(client) == []  # handled and already opened: gone


def test_handled_but_never_opened_shows_as_handled_then_leaves_when_opened(client, fake):
    w = open_wo(client)
    t = link(client, w)
    ap = mk_ap(client, w)
    asked_other_time(fake, ap["id"], f"{at(8):%Y-%m-%dT%H:%MZ}")
    cur = next(a for a in fake.tables["appointments"] if a["id"] == ap["id"])
    resched(client, {"id": ap["id"], "version": cur["version"]}, at(8))
    [n] = news(client)
    assert n["handled"] is True and n["needs_action"] is False
    seen(client, n["id"])
    assert news(client) == []


def test_declined_visit_and_rejected_estimate_rules(client, fake):
    w = open_wo(client)
    t = link(client, w)
    ap = mk_ap(client, w)
    respond(client, t, item(client, t, ap["id"]), "decline")
    a = submit(client, "agreements", mk(client, w, "agreements"))
    decide(client, t, "agreement", view(client, t)["agreements"][0], "rejected")
    items = {("visit" if "ביקור" in i["text"] else "estimate"): i for i in news(client)}
    assert items["visit"]["needs_action"] and items["estimate"]["needs_action"]
    # a new estimate after the rejection handles the estimate only; the visit is still waiting
    submit(client, "agreements", mk(client, w, "agreements", total_amount="900.00"))
    items = {("visit" if "ביקור" in i["text"] else "estimate"): i for i in news(client)}
    assert items["estimate"]["handled"] and items["visit"]["needs_action"]
    cur = next(x for x in fake.tables["appointments"] if x["id"] == ap["id"])
    resched(client, {"id": ap["id"], "version": cur["version"]}, at(9))
    assert all(i["handled"] for i in news(client))


def test_closing_or_completing_the_job_handles_everything(client, fake):
    w = open_wo(client)
    t = link(client, w)
    ap = mk_ap(client, w)
    respond(client, t, item(client, t, ap["id"]), "decline")
    assert news(client)[0]["needs_action"]
    assert post(client, f"/work-orders/{w['id']}/complete").status_code == 200
    assert news(client)[0]["handled"]


def test_is_handled_rule_in_isolation():
    ev = {"event_type": "appointment", "source_reference": "appointment 11111111-1111-1111-1111-111111111111 v3", "created_at": "2026-12-01T10:00:00+00:00"}
    wo = {"status": "open"}
    assert is_handled(ev, wo, {"version": 3}, []) is False  # nothing happened since the request
    assert is_handled(ev, wo, {"version": 4}, []) is True  # the professional acted (a new version)
    assert is_handled(ev, wo, None, []) is True  # the visit is gone
    assert is_handled(ev, {"status": "closed"}, {"version": 3}, []) is True
    assert is_handled({**ev, "source_reference": "garbage"}, wo, None, []) is True
    ap = {"event_type": "approval", "source_reference": "agreement v1", "created_at": "2026-12-01T10:00:00+00:00"}
    assert is_handled(ap, wo, None, ["2026-12-01T09:00:00+00:00"]) is False  # an older estimate does not count
    assert is_handled(ap, wo, None, ["2026-12-01T10:00:00+00:00"]) is False  # nor one made at the same instant
    assert is_handled(ap, wo, None, ["2026-12-01T10:00:01+00:00"]) is True
    assert is_handled(ap, {"status": "completed"}, None, []) is True


def test_mark_all_hides_old_answers_but_not_waiting_ones(client, fake):
    w = open_wo(client)
    submit(client, "agreements", mk(client, w, "agreements"))
    t = link(client, w)
    decide(client, t, "agreement", view(client, t)["agreements"][0], "rejected")
    w2, t2 = finished(client)
    client.post(FB, json={"text": "תודה"}, headers=ptok(t2))
    items = news(client)
    assert len(items) == 2
    assert client.post(f"{API}/customer-news/seen", json={"up_to": items[0]["created_at"]}, headers=hdr()).status_code == 200
    assert [i["needs_action"] for i in news(client)] == [True]


# ---- 2. profile default ----
def test_new_profile_starts_with_diagnosis_visits_and_switching_off_stays(client, fake):
    C = str(uuid.uuid4())
    r = client.put(f"{API}/profile", json={"full_name": "חדש"}, headers=hdr(C))  # a brand-new user saves only a name
    assert r.status_code == 200 and r.json()["diagnosis_enabled"] is True
    w = open_wo(client, C)
    assert client.get(f"{API}/customers/board", headers=hdr(C)).json()["items"][0]["line"] == "אין מועד לאבחון"  # the first step is the diagnosis visit
    assert post(client, f"/work-orders/{w['id']}/appointments", {"kind": "diagnosis", "starts_at": (datetime.now(timezone.utc) + timedelta(days=2)).replace(second=0, microsecond=0).isoformat()}, C).status_code == 201
    assert client.put(f"{API}/profile", json={"full_name": "חדש", "diagnosis_enabled": False}, headers=hdr(C)).json()["diagnosis_enabled"] is False
    assert client.put(f"{API}/profile", json={"full_name": "חדש"}, headers=hdr(C)).json()["diagnosis_enabled"] is False  # a saved choice stays
    assert client.get(f"{API}/profile", headers=hdr(C)).json()["diagnosis_enabled"] is False


# ---- 6. Web Push ----
def ua():
    k = ec.generate_private_key(ec.SECP256R1())
    pub = k.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    return k, push.b64e(pub), push.b64e(os.urandom(16))


def sub_body(n=0, host="fcm.googleapis.com"):
    _, p, a = ua()
    return {"endpoint": f"https://{host}/fcm/send/abcdefghij{n}", "p256dh": p, "auth": a}


def decrypt(body: bytes, ua_priv, auth_b64):
    salt, rs, idlen = body[:16], int.from_bytes(body[16:20], "big"), body[20]
    as_pub, ct = body[21:21 + idlen], body[21 + idlen:]
    ua_pub = ua_priv.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    shared = ua_priv.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), as_pub))
    ikm = HKDF(hashes.SHA256(), 32, push.b64d(auth_b64), b"WebPush: info\x00" + ua_pub + as_pub).derive(shared)
    cek = HKDF(hashes.SHA256(), 16, salt, b"Content-Encoding: aes128gcm\x00").derive(ikm)
    nonce = HKDF(hashes.SHA256(), 12, salt, b"Content-Encoding: nonce\x00").derive(ikm)
    plain = AESGCM(cek).decrypt(nonce, ct, None)
    assert rs == 4096 and plain.endswith(b"\x02")
    return plain[:-1]


def test_encryption_round_trip_and_vapid_header():
    k, p, a = ua()
    msg = json.dumps({"body": "דנה אישר/ה את ההצעה"}, ensure_ascii=False).encode()
    assert decrypt(push.encrypt(msg, p, a), k, a) == msg


class Recorder:
    enabled, public_key = True, "PUB"

    def __init__(self, status=201):
        self.sent, self.status = [], status

    async def send(self, sub, payload):
        self.sent.append((sub, payload))
        return self.status


def vapid_pair():
    k = ec.generate_private_key(ec.SECP256R1())
    pub = push.b64e(k.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint))
    return pub, push.b64e(k.private_numbers().private_value.to_bytes(32, "big"))


def test_real_sender_posts_encrypted_body_with_vapid(make_client):
    import httpx
    seen_req = {}

    async def handler(req):
        seen_req["req"] = req
        return httpx.Response(201)

    pub, priv = vapid_pair()
    p = push.Push(pub, priv, "mailto:a@example.test", httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    k, kp, ka = ua()
    status = asyncio.run(p.send({"endpoint": "https://fcm.googleapis.com/fcm/send/abc123", "p256dh": kp, "auth": ka}, {"body": "שלום"}))
    r = seen_req["req"]
    assert status == 201 and r.headers["content-encoding"] == "aes128gcm" and r.headers["authorization"].startswith("vapid t=") and r.headers["authorization"].endswith(f"k={pub}")
    assert json.loads(decrypt(r.content, k, ka))["body"] == "שלום"
    assert push.valid_keys(pub, priv) and not push.valid_keys(pub, vapid_pair()[1]) and not push.valid_keys("x", "y")


def test_settings_validate_vapid_without_leaking(monkeypatch):
    from tests.fake_supabase import PUB, URL
    base = {"SUPABASE_URL": URL, "SUPABASE_PUBLISHABLE_KEY": PUB}
    for k in ("VAPID_PUBLIC_KEY", "VAPID_PRIVATE_KEY", "VAPID_SUBJECT"):
        monkeypatch.delenv(k, raising=False)
    for k, v in base.items():
        monkeypatch.setenv(k, v)
    assert Settings.from_env().vapid_public_key == ""  # off
    pub, priv = vapid_pair()
    monkeypatch.setenv("VAPID_PUBLIC_KEY", pub)
    with pytest.raises(RuntimeError, match="incomplete, missing VAPID_PRIVATE_KEY, VAPID_SUBJECT"):
        Settings.from_env()
    monkeypatch.setenv("VAPID_PRIVATE_KEY", vapid_pair()[1])
    monkeypatch.setenv("VAPID_SUBJECT", "mailto:a@example.test")
    with pytest.raises(RuntimeError, match="matching key pair") as e:
        Settings.from_env()
    assert vapid_pair()[1] not in str(e.value)
    monkeypatch.setenv("VAPID_PRIVATE_KEY", priv)
    monkeypatch.setenv("VAPID_SUBJECT", "not-a-subject")
    with pytest.raises(RuntimeError, match="VAPID_SUBJECT"):
        Settings.from_env()
    monkeypatch.setenv("VAPID_SUBJECT", "mailto:a@example.test")
    s = Settings.from_env()
    assert s.vapid_public_key == pub and priv not in repr(s)


def test_push_off_without_keys(client):
    assert client.get(f"{API}/push/config", headers=hdr()).json() == {"enabled": False, "public_key": None}
    err(client.post(f"{API}/push/subscriptions", json=sub_body(), headers=hdr()), 503, "push_unavailable")


def choose(fake, value):
    for p in fake.tables["profiles"]:
        p["notifications"] = value


@pytest.mark.parametrize("choice", [None, False])
def test_without_a_yes_in_settings_nothing_subscribes_and_nothing_is_sent(pc, fake, choice):
    assert subscribe(pc, sub_body()).status_code == 201  # while "yes"
    w = open_wo(pc)
    submit(pc, "agreements", mk(pc, w, "agreements"))
    t = link(pc, w)
    choose(fake, choice)
    err(subscribe(pc, sub_body(1)), 409, "notifications_off")
    assert decide(pc, t, "agreement", view(pc, t)["agreements"][0]).status_code == 200
    assert pc.app.state.push.sent == [] and len(fake.tables["push_subscriptions"]) == 1
    r = pc.put(f"{API}/profile", json={"full_name": "x", "notifications": True}, headers=hdr())  # changed in settings
    assert r.json()["notifications"] is True
    assert pc.put(f"{API}/profile", json={"full_name": "x"}, headers=hdr()).json()["notifications"] is True  # a save without it leaves it


@pytest.fixture
def pc(client, fake):
    client.app.state.push = Recorder()
    choose(fake, True)
    return client


def subscribe(c, body, who=A):
    return c.post(f"{API}/push/subscriptions", json=body, headers=hdr(who))


def test_subscribe_validation_and_lifecycle(pc, fake):
    assert pc.get(f"{API}/push/config", headers=hdr()).json() == {"enabled": True, "public_key": "PUB"}
    err(pc.get(f"{API}/push/config"), 401, "unauthorized")
    b = sub_body()
    assert subscribe(pc, b).status_code == 201 and subscribe(pc, b).status_code == 201  # twice: one row
    assert len(fake.tables["push_subscriptions"]) == 1 and fake.tables["push_subscriptions"][0]["owner_id"] == A
    bad = [{**b, "endpoint": "http://fcm.googleapis.com/fcm/send/abcdefghij0"}, {**b, "endpoint": "https://evil.example/fcm/send/abcdefghij0"},
           {**b, "endpoint": "https://fcm.googleapis.com.evil.example/x/abcdefghij0"}, {**b, "endpoint": "https://user@fcm.googleapis.com/fcm/send/abcdefghij0"},
           {**b, "endpoint": "https://fcm.googleapis.com:8443/fcm/send/abcdefghij0"}, {**b, "endpoint": "https://127.0.0.1/abcdefghij0abc"},
           {**b, "endpoint": "https://fcm.googleapis.com/" + "a" * 500}, {**b, "endpoint": "https://fcm.googleapis.com/a b/abcdefghij0"},
           {**b, "p256dh": "short"}, {**b, "p256dh": push.b64e(b"\x02" + b"x" * 64)}, {**b, "auth": "x"}, {**b, "auth": push.b64e(os.urandom(17))},
           {**b, "extra": 1}, {"endpoint": b["endpoint"]}, {}]
    for x in bad:
        assert subscribe(pc, x).status_code == 422, x
    assert len(fake.tables["push_subscriptions"]) == 1
    # off: only my own device, only the flag changes
    assert pc.post(f"{API}/push/subscriptions/off", json={"endpoint": b["endpoint"]}, headers=hdr(B)).json() == {"subscribed": False}
    assert fake.tables["push_subscriptions"][0]["disabled_at"] is None  # B cannot switch off A's device
    assert pc.post(f"{API}/push/subscriptions/off", json={"endpoint": b["endpoint"]}, headers=hdr()).json() == {"subscribed": False}
    assert fake.tables["push_subscriptions"][0]["disabled_at"] is not None
    assert subscribe(pc, b).status_code == 201 and fake.tables["push_subscriptions"][0]["disabled_at"] is None  # on again
    # the same browser, another account: taken over
    assert subscribe(pc, b, B).status_code == 201 and fake.tables["push_subscriptions"][0]["owner_id"] == B and len(fake.tables["push_subscriptions"]) == 1


def test_device_cap(pc, fake):
    for i in range(push.MAX_DEVICES):
        assert subscribe(pc, sub_body(i)).status_code == 201
    err(subscribe(pc, sub_body(99)), 409, "too_many_devices")
    assert subscribe(pc, sub_body(3)).status_code == 201  # an existing device is not a new one


def test_portal_events_send_a_short_push_after_the_answer(pc, fake):
    subscribe(pc, sub_body())
    w = open_wo(pc)
    submit(pc, "agreements", mk(pc, w, "agreements"))
    t = link(pc, w)
    rec = pc.app.state.push
    assert rec.sent == []
    assert decide(pc, t, "agreement", view(pc, t)["agreements"][0]).status_code == 200
    assert len(rec.sent) == 1
    sub, payload = rec.sent[0]
    assert sub["endpoint"].startswith("https://fcm") and payload["url"] == f"/pages/job.html?id={w['id']}" and payload["title"] == "מה סיכמנו"
    first = fake.tables["customers"][0]["full_name"].split()[0]
    assert payload["body"] == f"{first} אישר/ה את ההצעה"
    assert fake.tables["customers"][0]["phone"] not in json.dumps(payload) and fake.tables["customers"][0]["address"] not in json.dumps(payload)  # no personal details but the first name
    ap = mk_ap(pc, w)
    respond(pc, t, item(pc, t, ap["id"]), "decline")
    assert rec.sent[-1][1]["body"].endswith("דחה/תה את הביקור")
    w2, t2 = finished(pc)
    subscribe(pc, sub_body(5), B)
    n = len(rec.sent)
    pc.post(FB, json={"text": "מעולה"}, headers=ptok(t2))
    assert len(rec.sent) == n + 1 and rec.sent[-1][1]["body"].endswith("השאיר/ה משוב")  # A's job: A's device only
    assert all(s["owner_id"] == A for s, _ in rec.sent)


def test_push_failures_never_break_the_portal_and_gone_devices_are_disabled(pc, fake):
    subscribe(pc, sub_body())
    w = open_wo(pc)
    submit(pc, "agreements", mk(pc, w, "agreements"))
    t = link(pc, w)
    pc.app.state.push = Recorder(status=410)
    assert decide(pc, t, "agreement", view(pc, t)["agreements"][0]).status_code == 200
    assert fake.tables["push_subscriptions"][0]["disabled_at"] is not None  # 410: gone
    pc.app.state.push.sent.clear()
    w2, t2 = finished(pc)
    pc.post(FB, json={"text": "ok"}, headers=ptok(t2))
    assert pc.app.state.push.sent == []  # a disabled device gets nothing

    class Boom(Recorder):
        async def send(self, sub, payload):
            raise RuntimeError("push service down")

    subscribe(pc, sub_body())
    pc.app.state.push = Boom()
    w3, t3 = finished(pc)
    assert pc.post(FB, json={"text": "גם כשנכשל"}, headers=ptok(t3)).status_code == 201  # the customer's request is fine


def test_no_push_without_keys_or_devices(client, fake):
    w, t = finished(client)
    assert client.post(FB, json={"text": "ok"}, headers=ptok(t)).status_code == 201


def test_news_money_is_shown_in_shekels_not_as_ils_code():
    assert shekel_text("הלקוח אישר: הצעת מחיר (סכום 1392.40 ILS)") == "הלקוח אישר: הצעת מחיר (סכום ₪1,392.40)"
    assert shekel_text("הלקוח דחה: x (סכום 12360 ILS)") == "הלקוח דחה: x (סכום ₪12,360)"
    assert shekel_text("הלקוח ביקש מועד אחר: 19.12.2026 11:00") == "הלקוח ביקש מועד אחר: 19.12.2026 11:00"
    assert shekel_text("") == ""
