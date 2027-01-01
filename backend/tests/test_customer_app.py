"""The customer's side of the app: app tokens made from a link, their end, their cap, and the customer's own phone notifications."""
from datetime import datetime, timedelta, timezone

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from app.services import push
from tests.conftest import A, B, hdr
from tests.helpers import API, link, mk, open_wo, post, ptok, sha, submit, view
from tests.test_auth import err

ENDPOINT = "https://fcm.googleapis.com/fcm/send/customer-device-1"
P256DH = push.b64e(ec.generate_private_key(ec.SECP256R1()).public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint))
AUTH = push.b64e(b"0123456789abcdef")
SUB = {"endpoint": ENDPOINT, "p256dh": P256DH, "auth": AUTH}


def save(client, token):
    return client.post(f"{API}/portal/app", headers=ptok(token))


def saved(client, w, who=A):
    r = save(client, link(client, w, who))
    assert r.status_code == 201, r.text
    return r.json()


def card(client, token):
    return client.get(f"{API}/portal/app", headers=ptok(token))


def rows(fake, kind="app"):
    return [t for t in fake.tables["portal_tokens"] if t["kind"] == kind]


def left(row):
    return datetime.fromisoformat(row["expires_at"]) - datetime.now(timezone.utc)


def test_a_live_link_makes_one_app_token_stored_as_a_hash_and_audited(client, fake):
    w = open_wo(client)
    lt = link(client, w)
    r = save(client, lt)
    assert r.status_code == 201 and r.headers["cache-control"] == "no-store"
    out = r.json()
    (t,) = rows(fake)
    assert t["token_hash"] == sha(out["token"]) and out["token"] != lt and out["job"] == w["id"] and out["id"] == t["id"]
    assert timedelta(days=29) < left(t) <= timedelta(days=30)
    assert out["token"] not in str(fake.tables)
    assert [a["action"] for a in fake.tables["audit_log"]].count("app_saved") == 1
    assert view(client, out["token"]) and view(client, lt)  # the link stays as it was


def test_an_app_token_makes_nothing_and_a_link_token_is_not_an_app(client, fake):
    w = open_wo(client)
    lt = link(client, w)
    at = save(client, lt).json()["token"]
    err(save(client, at), 404, "not_found")
    for method, path, body in (("get", "/portal/app", None), ("post", "/portal/app/remove", None), ("get", "/portal/push", None),
                               ("post", "/portal/push", SUB), ("post", "/portal/push/off", None)):
        kw = {"json": body} if body else {}
        err(getattr(client, method)(API + path, headers=ptok(lt), **kw), 404, "not_found")
    assert len(rows(fake)) == 1


@pytest.mark.parametrize("token", ["", "x" * 43, "<script>", "a" * 500])
def test_junk_tokens_get_the_single_404(client, token):
    r = client.post(f"{API}/portal/app", headers={"X-Portal-Token": token})
    err(r, 404, "not_found")


def test_the_card_says_what_waits_and_nothing_of_another_job(client, fake):
    w = open_wo(client, title="<b>נזילה</b> במטבח")
    at = saved(client, w)["token"]
    assert card(client, at).json() == {"job": w["id"], "business": "x", "title": "<b>נזילה</b> במטבח", "state": "open", "visit_at": None, "asks": []}
    submit(client, "agreements", mk(client, w, "agreements"))
    out = card(client, at).json()
    assert out["state"] == "waiting" and out["asks"] == ["agreement"]
    other = open_wo(client, B, title="של אחר")
    bt = saved(client, other, B)["token"]
    assert card(client, bt).json()["title"] == "של אחר" and "של אחר" not in card(client, at).text


def test_card_states_visit_work_finished(client, fake):
    w = open_wo(client)
    at = saved(client, w)["token"]
    when = (datetime.now(timezone.utc) + timedelta(days=2)).replace(second=0, microsecond=0)
    r = post(client, f"/work-orders/{w['id']}/appointments", {"kind": "work", "starts_at": when.isoformat()})
    assert r.status_code == 201, r.text
    fake.tables["appointments"][0].update(status="confirmed")
    out = card(client, at).json()
    assert out["state"] == "visit" and datetime.fromisoformat(out["visit_at"]) == when
    wo = fake.by_id("work_orders", w["id"])
    wo["status"] = "in_progress"
    assert card(client, at).json()["state"] == "work"
    wo["status"] = "completed"
    assert card(client, at).json()["state"] == "finished"


def test_use_extends_an_open_job_once_a_day_and_never_a_finished_one(client, fake):
    w = open_wo(client)
    at = saved(client, w)["token"]
    (t,) = rows(fake)
    first = t["expires_at"]
    view(client, at)
    assert t["expires_at"] == first  # the same day: not written again
    soon = (datetime.now(timezone.utc) + timedelta(days=3)).isoformat()
    t["expires_at"] = soon
    assert view(client, at)["expires_at"] == t["expires_at"] and timedelta(days=29) < left(t) <= timedelta(days=30)
    r = client.post(f"{API}/work-orders/{w['id']}/complete", headers=hdr(A))
    assert r.status_code == 200, r.text
    assert timedelta(days=13) < left(t) <= timedelta(days=14)  # ends like the links
    capped = t["expires_at"]
    view(client, at)
    assert t["expires_at"] == capped


def test_saved_from_the_link_of_a_finished_job_ends_with_that_link(client, fake):
    w = open_wo(client)
    client.post(f"{API}/work-orders/{w['id']}/complete", headers=hdr(A))
    lt = link(client, w)
    save(client, lt)
    assert rows(fake)[0]["expires_at"] == rows(fake, "link")[0]["expires_at"]


def test_app_and_links_are_capped_apart(client, fake):
    w = open_wo(client)
    lt = link(client, w)
    tokens = [save(client, lt).json()["token"] for _ in range(7)]
    assert [t["revoked_at"] is None for t in rows(fake)] == [False, False, True, True, True, True, True]
    assert view(client, lt)  # the link was not counted out by the app tokens
    for _ in range(6):
        link(client, w)
    assert card(client, tokens[-1]).status_code == 200  # and links never end an app token
    err(card(client, tokens[0]), 404, "not_found")


def test_everything_that_ends_links_ends_app_tokens(client, fake):
    w = open_wo(client)
    at = saved(client, w)["token"]
    assert client.delete(f"{API}/work-orders/{w['id']}/portal-link", headers=hdr(A)).status_code == 200
    err(card(client, at), 404, "not_found")
    # the customer's phone changed
    at = saved(client, w)["token"]
    r = client.patch(f"{API}/customers/{w['customer_id']}", json={"phone": "050-9999999"}, headers=hdr(A))
    assert r.status_code == 200, r.text
    err(card(client, at), 404, "not_found")
    # expired
    at = saved(client, w)["token"]
    rows(fake)[-1]["expires_at"] = (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat()
    err(card(client, at), 404, "not_found")  # and use does not revive it


def test_remove_from_phone_ends_only_that_device(client, fake):
    w = open_wo(client)
    lt = link(client, w)
    one, two = (save(client, lt).json()["token"] for _ in range(2))
    assert client.post(f"{API}/portal/app/remove", headers=ptok(one)).json() == {"removed": True}
    err(card(client, one), 404, "not_found")
    assert card(client, two).status_code == 200 and view(client, lt)


# ---- the customer's notifications ----
class Sent(list):
    async def __call__(self, sub, payload):
        self.append((sub["endpoint"], payload))
        return self.status


@pytest.fixture
def pushed(client):
    p = client.app.state.push
    p._key, p.public_key = ec.generate_private_key(ec.SECP256R1()), "pub"
    sent = Sent()
    sent.status = 201
    p.send = sent
    return sent


def subscribe(client, token, body=SUB):
    return client.post(f"{API}/portal/push", json=body, headers=ptok(token))


def test_push_without_server_keys_is_off(client):
    at = saved(client, open_wo(client))["token"]
    assert client.get(f"{API}/portal/push", headers=ptok(at)).json() == {"enabled": False, "public_key": None}
    err(subscribe(client, at), 503, "push_unavailable")


def test_push_refuses_another_host(client, pushed):
    at = saved(client, open_wo(client))["token"]
    assert subscribe(client, at, {**SUB, "endpoint": "https://evil.example.test/push/123456"}).status_code == 422
    assert subscribe(client, at, {**SUB, "auth": "short"}).status_code == 422


def test_only_who_turned_it_on_is_told_and_only_the_business_name(client, fake, pushed):
    fake.tables["profiles"][0]["business_name"] = "אינסטלציה בדויה"
    w = open_wo(client, title="נזילה סודית", address="הרצל 1")
    info = saved(client, w)
    submit(client, "agreements", mk(client, w, "agreements"))
    assert pushed == []  # saved, but notifications were never turned on
    assert subscribe(client, info["token"]).status_code == 201 and subscribe(client, info["token"]).status_code == 201  # twice: one row
    assert len(fake.tables["customer_push_subscriptions"]) == 1
    submit(client, "changes", mk(client, w, "changes"))
    assert pushed == []  # saved is not sent
    link(client, w)  # the send press
    assert pushed == [(ENDPOINT, {"title": "מה סיכמנו", "body": "אינסטלציה בדויה: מחכה לך תשובה",
                                  "url": f"/pages/portal.html?app={info['id']}", "tag": f"c-{w['id']}"})]
    assert not any(x in str(pushed) for x in ("נזילה", "הרצל", "1000", "100.00"))


def test_only_the_send_press_and_a_cancel_tell_one_notification_each(client, fake, pushed):
    w = open_wo(client)
    at = saved(client, w)["token"]
    subscribe(client, at)
    link(client, w)
    assert pushed == []  # nothing waits: a link alone says nothing
    submit(client, "permissions", mk(client, w, "permissions"))
    when = (datetime.now(timezone.utc) + timedelta(days=2)).replace(second=0, microsecond=0)
    a = post(client, f"/work-orders/{w['id']}/appointments", {"kind": "work", "starts_at": when.isoformat()}).json()
    r = post(client, f"/appointments/{a['id']}/reschedule", {"version": a["version"], "starts_at": (when + timedelta(days=1)).isoformat()})
    assert r.status_code == 200, r.text
    assert pushed == []  # creating, submitting and moving do not tell
    link(client, w)
    r = post(client, f"/appointments/{a['id']}/cancel", {"version": r.json()["version"]})
    assert r.status_code == 200, r.text
    assert [p["body"].split(": ")[1] for _, p in pushed] == ["מחכה לך תשובה", "יש עדכון"]


def test_ended_off_and_gone_are_not_sent_and_a_failure_never_fails_the_professional(client, fake, pushed):
    w = open_wo(client)
    at = saved(client, w)["token"]
    subs = fake.tables["customer_push_subscriptions"]
    submit(client, "changes", mk(client, w, "changes"))
    subscribe(client, at)
    client.post(f"{API}/portal/push/off", headers=ptok(at))
    assert subs == []  # turned off: deleted
    link(client, w)
    assert pushed == []
    subscribe(client, at)
    client.post(f"{API}/portal/app/remove", headers=ptok(at))
    assert subs == []  # removed from the phone: deleted
    at = saved(client, w)["token"]
    subscribe(client, at)
    client.delete(f"{API}/work-orders/{w['id']}/portal-link", headers=hdr(A))
    assert subs == []
    link(client, w)
    assert pushed == []  # the token ended: nothing is sent
    at = saved(client, w)["token"]
    subscribe(client, at)
    pushed.status = 410
    link(client, w)
    assert len(pushed) == 1 and subs == []

    async def boom(*_):
        raise RuntimeError("x")

    subscribe(client, at)
    client.app.state.push.send = boom
    link(client, w)  # 201 although sending broke


def test_a_revoke_or_a_finish_while_the_app_token_is_made(client, fake):
    w = open_wo(client)
    lt = link(client, w)
    real = fake.new_portal_tokens

    def during(change):
        def hook(row, role, sub):
            real(row, role, sub)
            if row.get("kind") == "app":
                change()
        fake.new_portal_tokens = hook

    link_row = fake.tables["portal_tokens"][-1]
    during(lambda: fake.tables["work_orders"][-1].update(status="completed"))
    r = save(client, lt)
    assert r.status_code == 201, r.text
    assert r.json()["expires_at"] == link_row["expires_at"] == rows(fake)[-1]["expires_at"]

    during(lambda: link_row.update(revoked_at=datetime.now(timezone.utc).isoformat()))
    assert save(client, lt).status_code == 404
    assert rows(fake)[-1]["revoked_at"]
