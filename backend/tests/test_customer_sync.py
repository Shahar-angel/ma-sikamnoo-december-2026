"""The full sync (docs/CUSTOMER_SYNC.md): invites, members, the app tokens a member gets, everything that ends them, and what never crosses."""
import uuid
from datetime import datetime, timedelta, timezone

import pytest

from app.services import portal, push
from tests.conftest import A, B, hdr
from tests.helpers import API, link, mk, open_wo, post, ptok, sha, submit
from tests.test_auth import err
from tests.test_customer_app import AUTH, P256DH, SUB

PHONE = "050-1234567"


def send(client, w, who=A):
    r = post(client, f"/work-orders/{w['id']}/portal-link", {}, who)
    assert r.status_code == 201, r.text
    return r.json()


def invite_of(out):
    assert "/join.html#" in out["invite_url"], out
    return out["invite_url"].split("#")[1]


def job(client, who=A, phone=PHONE, customer=None, title="נזילה", sent=True):
    """An open job of a customer with this phone; sent: a link went out."""
    if customer is None:
        customer = post(client, "/customers", {"full_name": "דנה", "phone": phone, "address": "הגפן 1"}, who).json()["id"]
    w = post(client, "/work-orders", {"customer_id": customer, "title": title}, who).json()
    r = client.patch(f"{API}/work-orders/{w['id']}", json={"status": "open"}, headers=hdr(who))
    assert r.status_code == 200, r.text
    if sent:
        send(client, w, who)
    return r.json()


def join(client, invite):
    r = client.post(f"{API}/portal/join", headers=ptok(invite))
    assert r.status_code == 201, r.text
    return r.json()


def joined(client, who=A, phone=PHONE, **kw):
    w = job(client, who, phone, sent=False, **kw)
    m = join(client, invite_of(send(client, w, who)))
    return w, m


def sync(client, member, held=()):
    r = client.post(f"{API}/portal/sync", json={"jobs": list(held)}, headers=ptok(member["token"]))
    assert r.status_code == 200, r.text
    return r.json()


def jobs_of(client, member):
    return {j["job"] for j in sync(client, member)["jobs"]}


def card(client, token):
    return client.get(f"{API}/portal/app", headers=ptok(token))


def rows(fake, kind, live=False):
    return [t for t in fake.tables["portal_tokens"] if t["kind"] == kind and (not live or t["revoked_at"] is None)]


def status(client, w, who=A):
    return client.get(f"{API}/customers/{w['customer_id']}/app", headers=hdr(who)).json()


def test_only_the_first_message_invites_and_a_second_press_within_minutes_does(client, fake):
    w = job(client, sent=False)
    first = send(client, w)
    invite = invite_of(first)
    assert send(client, w)["invite_url"]  # pressed again, nothing opened yet
    old = (datetime.now(timezone.utc) - timedelta(minutes=11)).isoformat()
    for t in rows(fake, "invite"):
        t["created_at"] = old
    assert send(client, w)["invite_url"] is None
    assert invite not in str(fake.tables) and any(t["token_hash"] == sha(invite) for t in rows(fake, "invite"))
    assert join(client, invite)["business"] == "x"


def test_an_opened_invite_is_not_repeated_and_a_failure_never_fails_the_sending(client, fake, monkeypatch):
    w = job(client, sent=False)
    invite = invite_of(send(client, w))
    assert client.get(f"{API}/portal/join", headers=ptok(invite)).json() == {"business": "x"}
    assert not rows(fake, "member")  # looking joins nothing
    assert send(client, w)["invite_url"] is None
    from app.core.errors import AppError

    async def boom(*a, **k):
        raise AppError(503, "service_unavailable", "x")

    monkeypatch.setattr(portal, "create_invite", boom)
    other = job(client, phone="052-7654321", sent=False)
    out = send(client, other)
    assert out["url"] and out["invite_url"] is None


def test_no_usable_phone_no_invite_and_no_button(client, fake):
    w = job(client, phone="123456", sent=False)
    assert send(client, w)["invite_url"] is None
    assert (status(client, w)["connected_since"], status(client, w)["can_invite"]) == (None, False)


OLD_ROUTES = [("get", "/portal", None), ("post", "/portal/answer", {"decision": "approved", "hash": "0" * 64}),
              ("post", "/portal/decisions", {"type": "agreement", "id": str(uuid.uuid4()), "version": 1, "decision": "approved", "view_hash": "0" * 64}),
              ("post", "/portal/feedback", {"text": "x"}), ("post", f"/portal/updates/{uuid.uuid4()}/seen", None),
              ("post", f"/portal/updates/{uuid.uuid4()}/question", None), ("post", "/portal/email", {"email": "a@b.co"}),
              ("get", f"/portal/attachments/{uuid.uuid4()}/url", None),
              ("post", f"/portal/appointments/{uuid.uuid4()}/response", {"response": "confirm", "version": 1, "view_hash": "0" * 64}),
              ("get", f"/portal/appointments/{uuid.uuid4()}/calendar.ics", None), ("post", "/portal/app", None), ("get", "/portal/app", None),
              ("post", "/portal/app/remove", None)]
NEW_ROUTES = [("get", "/portal/join", None), ("post", "/portal/join", None), ("post", "/portal/sync", {"jobs": []}), ("post", "/portal/leave", None)]
PUSH_ROUTES = [("get", "/portal/push", None), ("post", "/portal/push", SUB), ("post", "/portal/push/off", None)]


def call(client, method, path, body, token):
    return getattr(client, method)(API + path, headers=ptok(token), **({"json": body} if body else {}))


def test_every_wrong_kind_is_the_same_404(client, fake):
    w = job(client, sent=False)
    invite = invite_of(send(client, w))
    m = join(client, invite)
    lt = link(client, w)
    at = sync(client, m)["jobs"][0]["token"]
    single = call(client, "get", "/portal", None, "x" * 43).json()
    for token, refused in ((invite, OLD_ROUTES + PUSH_ROUTES + NEW_ROUTES[2:]), (m["token"], OLD_ROUTES + NEW_ROUTES[:2]),
                           (lt, NEW_ROUTES + PUSH_ROUTES), (at, NEW_ROUTES)):
        for method, path, body in refused:
            r = call(client, method, path, body, token)
            assert r.status_code == 404 and r.json() == single, (path, r.text)
    assert len(rows(fake, "member")) == 1 and len(rows(fake, "invite")) == 1  # a member makes neither


def test_join_makes_a_member_once_returned_and_sync_brings_the_jobs_and_they_work(client, fake):
    w = job(client, sent=False)
    m = join(client, invite_of(send(client, w)))
    (row,) = rows(fake, "member")
    assert row["token_hash"] == sha(m["token"]) and m["token"] not in str(fake.tables) and m["customer"] == w["customer_id"]
    out = sync(client, m)
    assert out["business"] == "x" and [j["job"] for j in out["jobs"]] == [w["id"]] and out["mine"] == [] and out["gone"] == []
    at = out["jobs"][0]["token"]
    assert card(client, at).json()["job"] == w["id"] and client.get(f"{API}/portal", headers=ptok(at)).status_code == 200
    again = sync(client, m, [w["id"]])
    assert again["jobs"] == [] and again["mine"] == [w["id"]]
    assert [a["action"] for a in fake.tables["audit_log"]].count("app_joined") == 1


def test_a_new_job_appears_only_once_sent_and_never_a_draft(client, fake):
    w, m = joined(client)
    assert jobs_of(client, m) == {w["id"]}
    draft = post(client, "/work-orders", {"customer_id": w["customer_id"], "title": "טיוטה"}).json()
    unsent = job(client, customer=w["customer_id"], sent=False)
    assert jobs_of(client, m) == {w["id"]}  # the member's token of w was replaced, never piled up
    assert len(rows(fake, "app", live=True)) == 1
    send(client, unsent)
    assert jobs_of(client, m) == {w["id"], unsent["id"]} and draft["id"] not in jobs_of(client, m)


def test_two_professionals_with_one_phone_never_cross(client, fake):
    wa, ma = joined(client, A)
    wb, mb = joined(client, B)
    assert jobs_of(client, ma) == {wa["id"]} and jobs_of(client, mb) == {wb["id"]}
    out = sync(client, ma, [wb["id"]])
    assert out["mine"] == [] and out["gone"] == [wb["id"]] and wb["id"] not in str(out["jobs"])
    assert client.get(f"{API}/customers/{wb['customer_id']}/app", headers=hdr(A)).status_code == 404
    assert client.post(f"{API}/customers/{wb['customer_id']}/app/invite", headers=hdr(A)).status_code == 404
    assert client.delete(f"{API}/customers/{wb['customer_id']}/app", headers=hdr(A)).status_code == 404


@pytest.mark.parametrize("other", ["+972501234567", "972 50 123 4567", "0501234567"])
def test_two_cards_of_one_professional_with_one_phone_in_two_formats(client, fake, other):
    w, m = joined(client)
    second = job(client, phone=other)
    assert jobs_of(client, m) == {w["id"], second["id"]}
    assert status(client, second)["connected_since"]  # the other card says the same


def test_stopped_links_end_the_job_for_members_and_the_cap_does_not(client, fake):
    w, m = joined(client)
    for _ in range(8):
        send(client, w)  # the cap revokes the oldest links: not a stop
    assert jobs_of(client, m) == {w["id"]}
    at = sync(client, m)["jobs"][0]["token"]
    assert client.delete(f"{API}/work-orders/{w['id']}/portal-link", headers=hdr(A)).status_code == 200
    err(card(client, at), 404, "not_found")
    out = sync(client, m, [w["id"]])
    assert out["jobs"] == [] and out["gone"] == [w["id"]]
    assert sync(client, m)["jobs"] == []
    send(client, w)  # sent again: it is back
    assert jobs_of(client, m) == {w["id"]}


def test_a_finished_job_ends_with_its_links_also_for_sync(client, fake):
    w, m = joined(client)
    at = sync(client, m)["jobs"][0]["token"]
    assert client.post(f"{API}/work-orders/{w['id']}/complete", headers=hdr(A)).status_code == 200
    cap = datetime.now(timezone.utc) + timedelta(days=14)
    (t,) = rows(fake, "app", live=True)
    assert datetime.fromisoformat(t["expires_at"]) <= cap and card(client, at).status_code == 200
    new = sync(client, m)["jobs"][0]
    assert datetime.fromisoformat(new["expires_at"]) <= cap
    for r in rows(fake, "link"):
        r["expires_at"] = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
    assert sync(client, m)["jobs"] == []


def test_members_are_capped_at_five_and_six_phones_never_fight(make_client, fake):
    client = make_client(portal_rate_limit_per_minute=100_000)
    w = job(client, sent=False)
    invite = invite_of(send(client, w))
    members = [join(client, invite) for _ in range(5)]
    lt = link(client, w)
    saved = [client.post(f"{API}/portal/app", headers=ptok(lt)).json()["token"] for _ in range(5)]  # and five phones that saved the link
    tokens = [sync(client, m)["jobs"][0]["token"] for m in members]
    for _ in range(3):  # each asks only for what it lacks: nothing is issued again and nothing ends
        assert all(sync(client, m, [w["id"]])["jobs"] == [] for m in members)
        assert all(card(client, t).status_code == 200 for t in tokens + saved)
    err(client.post(f"{API}/portal/join", headers=ptok(invite)), 404, "not_found")  # full: refused, nobody is pushed out
    assert all(card(client, t).status_code == 200 for t in tokens + saved)


def test_invites_expire_and_members_live_90_days_from_use(client, fake):
    w = job(client, sent=False)
    invite = invite_of(send(client, w))
    m = join(client, invite)
    join(client, invite)  # again: an iPhone, in Safari and then in the installed app
    for t in rows(fake, "invite"):
        t["expires_at"] = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
    err(client.post(f"{API}/portal/join", headers=ptok(invite)), 404, "not_found")
    row = rows(fake, "member")[0]
    assert timedelta(days=89) < datetime.fromisoformat(row["expires_at"]) - datetime.now(timezone.utc) <= timedelta(days=90)
    row["expires_at"] = (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()
    sync(client, m)
    assert datetime.fromisoformat(row["expires_at"]) - datetime.now(timezone.utc) > timedelta(days=89)
    soon = row["expires_at"]
    sync(client, m)
    assert row["expires_at"] == soon  # at most once a day
    row["expires_at"] = (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat()
    err(call(client, "post", "/portal/sync", {"jobs": []}, m["token"]), 404, "not_found")


def ended(client, w, m, invite, at):
    err(call(client, "post", "/portal/sync", {"jobs": []}, m["token"]), 404, "not_found")
    err(client.post(f"{API}/portal/join", headers=ptok(invite)), 404, "not_found")
    err(card(client, at), 404, "not_found")
    assert status(client, w)["connected_since"] is None


@pytest.mark.parametrize("how", ["disconnect", "phone"])
def test_disconnect_and_a_new_phone_end_everything_of_the_app(client, fake, how):
    w = job(client, sent=False)
    invite = invite_of(send(client, w))
    m = join(client, invite)
    lt = link(client, w)
    at = sync(client, m)["jobs"][0]["token"]
    linked = client.post(f"{API}/portal/app", headers=ptok(lt)).json()["token"]
    assert status(client, w)["connected_since"]
    if how == "disconnect":
        assert client.delete(f"{API}/customers/{w['customer_id']}/app", headers=hdr(A)).json() == {"disconnected": True}
        assert client.get(f"{API}/portal", headers=ptok(lt)).status_code == 200  # the plain links keep working
        assert any(a["action"] == "app_disconnected" for a in fake.tables["audit_log"])
    else:
        assert client.patch(f"{API}/customers/{w['customer_id']}", json={"phone": "052-9999999"}, headers=hdr(A)).status_code == 200
        err(client.get(f"{API}/portal", headers=ptok(lt)), 404, "not_found")
    ended(client, w, m, invite, at)
    err(card(client, linked), 404, "not_found")


def test_leaving_ends_the_member_and_the_tokens_it_got(client, fake):
    w, m = joined(client)
    at = sync(client, m)["jobs"][0]["token"]
    assert client.post(f"{API}/portal/leave", headers=ptok(m["token"])).json() == {"left": True}
    err(card(client, at), 404, "not_found")
    err(call(client, "post", "/portal/sync", {"jobs": []}, m["token"]), 404, "not_found")


def test_sync_takes_ids_only_and_at_most_100(client, fake):
    _, m = joined(client)
    for body in ({"jobs": ["<b>"]}, {"jobs": [str(uuid.uuid4())] * 101}, {"jobs": [], "phone": PHONE}, {}):
        assert client.post(f"{API}/portal/sync", json=body, headers=ptok(m["token"])).status_code == 422, body


def test_a_joined_phone_hears_of_a_new_job_once(client, fake, monkeypatch):
    sent = []

    class Fake:
        enabled, public_key = True, "k"

        async def send(self, sub, payload):
            sent.append((sub["endpoint"], payload))
            return 201

    w, m = joined(client)
    client.app.state.push = Fake()
    sub = lambda token, n: client.post(f"{API}/portal/push", json={**SUB, "endpoint": SUB["endpoint"] + n}, headers=ptok(token))
    assert sub(m["token"], "phone").status_code == 201
    new = job(client, customer=w["customer_id"], sent=False)
    submit(client, "agreements", mk(client, new, "agreements"))
    send(client, new)
    ((_, got),) = sent
    assert got["url"] == "/pages/my.html?list=1" and got["body"] == "x: מחכה לך תשובה" and got["tag"] == f"c-{new['id']}"
    at = next(j for j in sync(client, m, [w["id"]])["jobs"])
    assert sub(at["token"], "phone").status_code == 201  # the same phone for the job too: one notification, that opens the job
    sent.clear()
    send(client, new)
    assert [p["url"] for _, p in sent] == [f"/pages/portal.html?app={at['id']}"]


# ---- the security review of 2.1.2027 ----

def expiry(t):
    return datetime.fromisoformat(t["expires_at"])


def test_a_used_invite_lives_one_more_day_and_is_never_lengthened(client, fake):
    w = job(client, sent=False)
    invite = invite_of(send(client, w))
    join(client, invite)
    now = datetime.now(timezone.utc)
    assert expiry(rows(fake, "invite")[0]) <= now + timedelta(hours=24, minutes=1)
    join(client, invite)  # the iPhone's installed app
    rows(fake, "invite")[0]["expires_at"] = (now + timedelta(hours=1)).isoformat()
    join(client, invite)
    assert expiry(rows(fake, "invite")[0]) <= now + timedelta(hours=1)


def test_the_card_says_how_many_phones_joined_and_whether_an_invite_is_open(client, fake):
    w = job(client, sent=False)
    invite = invite_of(send(client, w))
    assert (status(client, w)["phones"], status(client, w)["invite_open"]) == (0, True)
    join(client, invite), join(client, invite)
    s = status(client, w)
    assert s["phones"] == 2 and s["last_joined"] >= s["connected_since"]
    client.delete(f"{API}/customers/{w['customer_id']}/app", headers=hdr(A))
    assert status(client, w)["invite_open"] is False


def test_stopping_the_links_of_a_job_ends_the_invite_and_no_new_one_goes_by_itself(client, fake):
    w = job(client, sent=False)
    invite = invite_of(send(client, w))
    client.delete(f"{API}/work-orders/{w['id']}/portal-link", headers=hdr(A))
    assert client.post(f"{API}/portal/join", headers=ptok(invite)).status_code == 404
    assert not send(client, w).get("invite_url")
    again = post(client, f"/customers/{w['customer_id']}/app/invite", {})
    assert again.status_code == 201, again.text  # the explicit resend still does


def test_a_full_card_refuses_a_new_phone_and_keeps_the_joined_ones(client, fake):
    w = job(client, sent=False)
    invite = invite_of(send(client, w))
    first = join(client, invite)
    for _ in range(portal.MAX_MEMBERS - 1):
        join(client, invite)
    r = client.post(f"{API}/portal/join", headers=ptok(invite))
    err(r, 404, "not_found")
    assert call(client, "post", "/portal/sync", {"jobs": []}, first["token"]).status_code == 200
    assert len(rows(fake, "member", live=True)) == portal.MAX_MEMBERS


def test_a_phone_that_asks_again_and_again_is_slowed(client, fake):
    w, m = joined(client)
    codes = [call(client, "post", "/portal/sync", {"jobs": []}, m["token"]).status_code for _ in range(12)]
    assert codes[:10] == [200] * 10 and codes[-1] == 429
    assert call(client, "post", "/portal/sync", {"jobs": [w["id"]]}, m["token"]).status_code == 200  # nothing to issue: not counted


@pytest.mark.parametrize("phone", ["050-0000000", "052-1111111"])
def test_a_filler_number_never_joins_two_cards(client, fake, phone):
    w, m = joined(client, phone=phone)
    other = job(client, phone=phone, title="אדם אחר")
    assert jobs_of(client, m) == {w["id"]}, other["id"]


def test_the_professionals_own_number_never_joins_two_cards_and_one_card_works_in_full(client, fake):
    assert client.put(f"{API}/profile", json={"full_name": "שחר", "phone": PHONE}, headers=hdr(A)).status_code == 200
    w, m = joined(client)
    mine = job(client, customer=w["customer_id"], title="עוד עבודה")
    other = job(client, title="כרטיס אחר")
    assert jobs_of(client, m) == {w["id"], mine["id"]}, other["id"]


def test_no_push_to_a_member_for_a_job_that_has_no_live_link(client, fake):
    sent = []

    class F:
        enabled, public_key = True, "k"

        async def send(self, s, p):
            sent.append(p)
            return 201

    w, m = joined(client)
    client.app.state.push = F()
    assert client.post(f"{API}/portal/push", json=SUB, headers=ptok(m["token"])).status_code == 201
    unsent = job(client, customer=w["customer_id"], sent=False)
    from tests.test_appointments import mk_ap
    a = mk_ap(client, unsent)
    assert post(client, f"/appointments/{a['id']}/cancel", {"version": a["version"]}).status_code == 200
    assert sent == []


def test_the_same_number_written_another_way_ends_nothing(client, fake):
    w, m = joined(client)
    r = client.patch(f"{API}/customers/{w['customer_id']}", json={"phone": "+972501234567", "full_name": "דנה לוי"}, headers=hdr(A))
    assert r.status_code == 200 and r.json()["full_name"] == "דנה לוי"
    assert status(client, w)["connected_since"] and rows(fake, "link", live=True)
    assert client.patch(f"{API}/customers/{w['customer_id']}", json={"phone": "050-1234567"}, headers=hdr(A)).status_code == 200
