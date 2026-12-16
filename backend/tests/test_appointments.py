"""P4b round 2: appointments, the customer's responses, the calendar files and my-appointments."""
import secrets
from datetime import datetime, timedelta, timezone

import pytest

from app.models.records import PROFESSIONAL_EVENT_TYPES, EventType
from app.services import ics
from tests.appointment_flow import appointment_story, z
from tests.conftest import A, B, hdr
from tests.money_flow import API as _API
from tests.test_auth import err
from tests.helpers import link, open_wo, post, ptok, sha, view
from tests.test_api import mk_customer, mk_wo

NOW = datetime.now(timezone.utc).replace(second=0, microsecond=0)


def at(days=5, minutes=0):
    return NOW + timedelta(days=days, minutes=minutes)


def mk_ap(client, w, who=A, expect=201, **over):
    body = {"kind": "work", "starts_at": z(at()), **over}
    r = post(client, f"/work-orders/{w['id']}/appointments", body, who)
    assert r.status_code == expect, r.text
    return r.json()


def item(client, tok, id):
    return next(i for i in view(client, tok)["appointments"] if i["id"] == id)


def respond(client, tok, it, response, expect=200, **over):
    body = {"version": it["version"], "view_hash": it.get("view_hash", "0" * 64), "response": response, **over}
    r = client.post(f"{_API}/portal/appointments/{it['id']}/response", json=body, headers=ptok(tok))
    assert r.status_code == expect, r.text
    return r.json()


def change(client, ap, what, who=A, expect=200, **body):
    r = post(client, f"/appointments/{ap['id']}/{what}", {"version": ap["version"], **body}, who)
    assert r.status_code == expect, r.text
    return r.json()


def resched(client, ap, starts, who=A, expect=200):
    return change(client, ap, "reschedule", who, expect, starts_at=z(starts))


@pytest.fixture
def w(client):
    return open_wo(client)


# ---- creating and listing ----
def test_create_shape_fee_and_validation(client, fake, w):
    ap = mk_ap(client, w, kind="diagnosis", net_amount="100", add_vat=True, note="<b>ביקור</b>", duration_minutes=90)
    assert (ap["status"], ap["version"], ap["fee_total"], ap["vat_rate"], ap["net_amount"], ap["needs_customer_approval"], ap["last_actor"]) == \
        ("proposed", 1, "118.00", "18.00", "100.00", True, "professional")
    assert ap["location"] == "רחוב הרצל 1, תל אביב" and ap["note"] == "<b>ביקור</b>" and "responded_by" not in ap
    sent = next(b for m, t, p, b, h in fake.log if t == "appointments" and m == "POST")
    assert sent["owner_id"] == A and "status" not in sent and "fee_total" not in sent and "location" not in sent and "version" not in sent
    free = mk_ap(client, w, kind="diagnosis")
    assert free["fee_total"] is None
    for bad in ({"kind": "work", "net_amount": "5"}, {"kind": "work", "add_vat": True}, {"kind": "diagnosis", "add_vat": True},
                {"kind": "diagnosis", "net_amount": "0"}, {"kind": "diagnosis", "net_amount": "-1"}, {"kind": "diagnosis", "net_amount": 1.005},
                {"kind": "diagnosis", "net_amount": "1", "add_vat": "yes"}, {"kind": "other"}, {"duration_minutes": 14}, {"duration_minutes": 721},
                {"note": " "}, {"note": "x" * 301}, {"note": "a\x00b"}, {"status": "confirmed"}, {"version": 5}, {"location": "x"}, {"fee_total": "1"},
                {"owner_id": B}, {"starts_at": "2030-01-01T10:00:00"}, {"starts_at": "בקרוב"}, {"starts_at": z(NOW - timedelta(minutes=1))},
                {"starts_at": z(at(days=800))}, {"starts_at": None}):
        r = post(client, f"/work-orders/{w['id']}/appointments", {"kind": "work", "starts_at": z(at()), **bad})
        assert r.status_code == 422, (bad, r.text)
        assert "בקרוב" not in r.text  # no echo of the input
    r = client.post(f"{_API}/work-orders/{w['id']}/appointments", content='{"kind":"work","starts_at":"%s","net_amount":NaN}' % z(at()), headers=hdr())
    assert r.status_code == 422
    mk_ap(client, w, starts_at=z(at(days=729)), duration_minutes=15)


def test_work_order_state_and_ownership(client, fake):
    w = open_wo(client)
    err(post(client, f"/work-orders/{w['id']}/appointments", {"kind": "work", "starts_at": z(at())}, B), 404, "not_found")
    draft = mk_wo(client, mk_customer(client)["id"])
    err(post(client, f"/work-orders/{draft['id']}/appointments", {"kind": "work", "starts_at": z(at())}), 409, "conflict")
    err(client.get(f"{_API}/work-orders/{w['id']}/appointments", headers=hdr(B)), 404, "not_found")
    mk_ap(client, w)
    assert len(client.get(f"{_API}/work-orders/{w['id']}/appointments", headers=hdr()).json()["items"]) == 1
    assert client.get(f"{_API}/work-orders/{w['id']}/appointments?limit=0", headers=hdr()).status_code == 422
    err(client.get(f"{_API}/work-orders/{w['id']}/appointments"), 401, "unauthorized")
    client.patch(f"{_API}/work-orders/{w['id']}", json={"status": "in_progress"}, headers=hdr())
    mk_ap(client, w)
    assert client.post(f"{_API}/work-orders/{w['id']}/complete", headers=hdr()).status_code == 200
    err(post(client, f"/work-orders/{w['id']}/appointments", {"kind": "work", "starts_at": z(at())}), 409, "conflict")


def test_audit_entries(client, fake, w):
    ap = mk_ap(client, w)
    ap = change(client, ap, "reschedule", starts_at=z(at(6)))
    change(client, ap, "cancel")
    actions = [r["action"] for r in fake.tables["audit_log"]]
    assert actions[-3:] == ["appointment_created", "appointment_rescheduled", "appointment_cancelled"]
    assert all(r["actor"] == "professional" for r in fake.tables["audit_log"][-3:])
    assert "tok" not in str(fake.tables["audit_log"][-3:])


def test_my_appointments_range_paging_isolation(client, fake, w):
    lo = at(1)
    a1, a2, a3 = (mk_ap(client, w, starts_at=z(at(d))) for d in (3, 2, 4))
    gone = mk_ap(client, w, starts_at=z(at(5)))
    change(client, gone, "cancel")
    other = open_wo(client, B)
    mk_ap(client, other, B, starts_at=z(at(3)))

    def get(who=A, **q):
        return client.get(f"{_API}/appointments", params={"from": z(lo), **q}, headers=hdr(who))

    r = get()
    assert r.status_code == 200 and [i["id"] for i in r.json()["items"]] == [a2["id"], a1["id"], a3["id"]]  # ordered, no cancelled, none of B's
    assert get(include_cancelled="true").json()["items"][-1]["id"] == gone["id"]
    first = r.json()["items"][0]
    assert (first["work_order_title"], first["customer_name"], first["customer_phone"]) == ("תיקון ברז", "דנה כהן", "050-123-4567")
    assert [i["id"] for i in get(limit=1, offset=1).json()["items"]] == [a1["id"]]
    assert [i["id"] for i in get(to=z(at(3, -1))).json()["items"]] == [a2["id"]]  # the end is exclusive
    assert [i["id"] for i in get(**{"from": z(at(3))}).json()["items"]] == [a1["id"], a3["id"]]  # the start is inclusive
    assert len(get(B).json()["items"]) == 1 and get(B).json()["items"][0]["id"] not in (a1["id"], a2["id"], a3["id"])
    n = len(fake.log)
    get(limit=100)
    gets = [(t) for m, t, *_ in fake.log[n:] if m == "GET"]
    assert gets == ["appointments", "work_orders", "customers"]  # joined in three queries, not one per row
    # limits
    assert client.get(f"{_API}/appointments", headers=hdr()).status_code == 422  # from is required: no tz data to compute "today in Israel"
    for q in ({"from": "2030-01-01T00:00:00"}, {"from": z(lo), "to": "2030-01-01T00:00:00"}, {"to": z(lo + timedelta(days=93))},
              {"to": z(lo)}, {"to": z(lo - timedelta(days=1))}, {"from": "x"}, {"limit": 101}, {"offset": -1}):
        r = client.get(f"{_API}/appointments", params={"from": z(lo), **q}, headers=hdr())
        assert r.status_code == 422, q
    assert get(to=z(lo + timedelta(days=92))).status_code == 200
    assert get(**{"from": "2026-12-01T00:00:00+02:00"}).status_code == 200  # an offset form, encoded by the client
    err(client.get(f"{_API}/appointments", params={"from": z(lo)}), 401, "unauthorized")


def test_filters_are_safe_by_construction():
    from app.services.supabase import any_ids, gte, lt
    assert gte(datetime(2026, 12, 1, 10, tzinfo=timezone(timedelta(hours=2)))) == "gte.2026-12-01T08:00:00.000000Z"
    assert lt(datetime(2026, 12, 1, tzinfo=timezone.utc)).startswith("lt.2026-12-01T00:00:00")
    assert gte(datetime(1, 1, 1, tzinfo=timezone.utc)) == "gte.0001-01-01T00:00:00.000000Z"  # G-18: the year is padded on glibc too
    from app.services.ics import _z
    assert _z(datetime(1, 1, 1, tzinfo=timezone.utc)) == "00010101T000000Z"
    for bad in ("2026-12-01", datetime(2026, 12, 1)):
        with pytest.raises((TypeError, AttributeError)):
            gte(bad)
    with pytest.raises(TypeError):
        any_ids({"x,y"})
    with pytest.raises(TypeError):
        any_ids(set())


# ---- reschedule and cancel ----
def test_reschedule_and_cancel_matrix(client, fake, w):
    ap = mk_ap(client, w)
    err(post(client, f"/appointments/{ap['id']}/reschedule", {"version": 1, "starts_at": z(at(6))}, B), 404, "not_found")
    err(post(client, f"/appointments/{ap['id']}/cancel", {"version": 1}, B), 404, "not_found")
    err(post(client, f"/appointments/{'0' * 8}-0000-4000-8000-{'0' * 12}/cancel", {"version": 1}), 404, "not_found")
    err(post(client, f"/appointments/{ap['id']}/reschedule", {"version": 2, "starts_at": z(at(6))}), 409, "stale_version")
    err(post(client, f"/appointments/{ap['id']}/cancel", {"version": 7}), 409, "stale_version")
    for bad in (z(NOW - timedelta(hours=1)), z(at(days=800)), "2030-01-01T10:00:00", "x"):
        assert post(client, f"/appointments/{ap['id']}/reschedule", {"version": 1, "starts_at": bad}).status_code == 422
    for extra in ({"status": "confirmed"}, {"fee_total": "1"}):
        assert post(client, f"/appointments/{ap['id']}/reschedule", {"version": 1, "starts_at": z(at(6)), **extra}).status_code == 422
    moved = resched(client, ap, at(6))
    assert (moved["status"], moved["version"], moved["needs_customer_approval"]) == ("proposed", 2, True)
    cancelled = change(client, moved, "cancel")
    assert (cancelled["status"], cancelled["version"], cancelled["needs_customer_approval"]) == ("cancelled", 3, False)
    err(post(client, f"/appointments/{ap['id']}/cancel", {"version": 3}), 409, "invalid_state")
    err(post(client, f"/appointments/{ap['id']}/reschedule", {"version": 3, "starts_at": z(at(7))}), 409, "invalid_state")
    sent = [b for m, t, p, b, h in fake.log if t == "appointments" and m == "PATCH"]
    assert all(set(b) <= {"starts_at", "status"} for b in sent)


def test_race_with_a_customer_response_is_a_conflict(client, fake, w):
    ap = mk_ap(client, w)
    tok = link(client, w)
    it = item(client, tok, ap["id"])

    def customer_answers(table, params):  # lands between the professional's read and write
        fake.before_patch = None
        fake.tables["appointments"][0].update(status="confirmed", version=2, confirmed_starts_at=fake.tables["appointments"][0]["starts_at"])

    fake.before_patch = customer_answers
    err(post(client, f"/appointments/{ap['id']}/reschedule", {"version": 1, "starts_at": z(at(6))}), 409, "status_changed")
    row = fake.tables["appointments"][0]
    assert (row["status"], row["version"], row["starts_at"][:10]) == ("confirmed", 2, z(at())[:10])  # the professional's move never happened

    def customer_declines(table, params):
        fake.before_patch = None
        fake.tables["appointments"][0].update(status="declined", version=3, confirmed_starts_at=None)

    fake.before_patch = customer_declines
    err(post(client, f"/appointments/{ap['id']}/cancel", {"version": 2}), 409, "status_changed")


def test_delay_rules_through_the_api(client, fake, w):
    ap = mk_ap(client, w)
    tok = link(client, w)
    respond(client, tok, item(client, tok, ap["id"]), "confirm")
    ap = fake.tables["appointments"][0] | {"version": 2}
    base = at()
    for minutes, status in ((15, "confirmed"), (30, "confirmed"), (45, "proposed")):
        out = change(client, ap, "reschedule", starts_at=z(base + timedelta(minutes=minutes)))
        assert out["status"] == status and out["needs_customer_approval"] is (status == "proposed")
        ap = out
    assert ap["confirmed_starts_at"] is None


# ---- the customer's side ----
def test_portal_view_lists_every_status_with_hashes_only_where_acting(client, fake, w):
    a = mk_ap(client, w, kind="diagnosis", net_amount="100", add_vat=True)
    b_ = mk_ap(client, w, starts_at=z(at(6)))
    c = mk_ap(client, w, starts_at=z(at(7)))
    change(client, c, "cancel")
    tok = link(client, w)
    v = view(client, tok)
    assert [i["id"] for i in v["appointments"]] == [a["id"], b_["id"], c["id"]] and v["professional"].keys() == {"business_name", "full_name", "phone", "website", "a11y_contact_name", "a11y_contact_phone", "a11y_contact_email"}
    ia, ib, ic = v["appointments"]
    assert ia["awaiting_response"] and len(ia["view_hash"]) == 64 and ia["actions"] == ["confirm", "decline", "other_time"]
    assert ia["fee"] == {"net_amount": "100.00", "vat_rate": "18.00", "total": "118.00"} and ib["fee"] is None
    assert not ic["awaiting_response"] and "view_hash" not in ic and ic["actions"] == []
    assert set(ia) == {"id", "kind", "starts_at", "duration_minutes", "location", "note", "fee", "version", "status", "requested_starts_at",
                       "response_note", "awaiting_response", "actions", "view_hash"}
    assert "owner_id" not in str(v["appointments"]) and "responded_by" not in str(v["appointments"])
    assert any(e["event_type"] == "appointment" for e in v["events"])
    # the fee is shown but never part of the agreed total
    assert v["agreed_total"] == "0.00"


def test_confirm_decline_other_time_and_their_rules(client, fake, w):
    tok = link(client, w)
    # confirm, once
    ap = mk_ap(client, w)
    it = item(client, tok, ap["id"])
    out = respond(client, tok, it, "confirm", note="מתאים מאוד")
    assert out == {"id": ap["id"], "status": "confirmed", "version": 2, "recorded": True}
    row = fake.tables["appointments"][0]
    assert row["responded_by"] == fake.tables["portal_tokens"][0]["id"] and row["response_note"] == "מתאים מאוד" and row["last_actor"] == "customer"
    err(client.post(f"{_API}/portal/appointments/{ap['id']}/response", json={"version": 1, "view_hash": it["view_hash"], "response": "confirm"},
                    headers=ptok(tok)), 409, "stale_version")  # replay of the same page
    after = item(client, tok, ap["id"])
    assert after["actions"] == [] and not after["awaiting_response"] and "view_hash" not in after and after["version"] == 2  # answered: information only
    for response, extra in (("confirm", {}), ("decline", {}), ("other_time", {"requested_starts_at": z(at(8))})):  # a second answer to the same version is refused, even with a made-up hash
        err(client.post(f"{_API}/portal/appointments/{ap['id']}/response", json={"version": 2, "view_hash": "0" * 64, "response": response, **extra}, headers=ptok(tok)), 409, "invalid_state")
    # another time, on a visit that has not been answered yet
    ot = mk_ap(client, w, starts_at=z(at(7)))
    out = respond(client, tok, item(client, tok, ot["id"]), "other_time", requested_starts_at=z(at(8)), note="לא מסתדר")
    row = next(r for r in fake.tables["appointments"] if r["id"] == ot["id"])
    assert out["status"] == "change_requested" and row["requested_starts_at"] == z(at(8)).replace("Z", "+00:00")
    assert item(client, tok, ot["id"])["actions"] == [] and item(client, tok, ot["id"])["requested_starts_at"].endswith("Z")
    # decline
    d = mk_ap(client, w, starts_at=z(at(9)))
    assert respond(client, tok, item(client, tok, d["id"]), "decline")["status"] == "declined"
    # other time with a note only
    n = mk_ap(client, w, starts_at=z(at(10)))
    assert respond(client, tok, item(client, tok, n["id"]), "other_time", note="בבוקר?")["status"] == "change_requested"
    # shape errors never reach the database
    s = mk_ap(client, w, starts_at=z(at(11)))
    it = item(client, tok, s["id"])
    before = len([1 for m, t, *_ in fake.log if t == "appointments" and m == "PATCH"])
    for bad in ({"response": "other_time"}, {"response": "confirm", "requested_starts_at": z(at(12))}, {"response": "decline", "requested_starts_at": z(at(12))},
                {"response": "other_time", "requested_starts_at": z(NOW - timedelta(days=1))}, {"response": "other_time", "requested_starts_at": z(at(days=900))},
                {"response": "other_time", "requested_starts_at": "2030-01-01T10:00:00"}, {"response": "cancel"}, {"response": "confirm", "extra": 1},
                {"response": "confirm", "note": ""}, {"response": "confirm", "note": "x" * 501}, {"response": "confirm", "view_hash": "zz"},
                {"response": "confirm", "version": 0}):
        body = {"version": it["version"], "view_hash": it["view_hash"], **bad}
        r = client.post(f"{_API}/portal/appointments/{s['id']}/response", json=body, headers=ptok(tok))
        assert r.status_code == 422, (bad, r.text)
    assert len([1 for m, t, *_ in fake.log if t == "appointments" and m == "PATCH"]) == before
    assert item(client, tok, s["id"])["version"] == 1
    # audit
    last = [r for r in fake.tables["audit_log"] if r["action"] == "appointment_response"]
    assert len(last) >= 4 and all(r["actor"] == "customer" for r in last) and tok not in str(last)


def test_portal_response_refusals(client, fake, w):
    ap = mk_ap(client, w)
    tok = link(client, w)
    it = item(client, tok, ap["id"])
    path = f"{_API}/portal/appointments/{ap['id']}/response"
    body = {"version": 1, "view_hash": it["view_hash"], "response": "confirm"}
    # tokens: none, malformed, unknown, another work order's, revoked, expired
    assert client.post(path, json=body).status_code == 404
    assert client.post(path, json=body, headers=ptok("x")).status_code == 404
    assert client.post(path, json=body, headers=ptok(secrets.token_urlsafe(32))).status_code == 404
    other = open_wo(client)
    otok = link(client, other)
    err(client.post(path, json=body, headers=ptok(otok)), 404, "not_found")  # the appointment exists, but not on this token's work order
    assert client.get(f"{_API}/portal/appointments/{ap['id']}/calendar.ics", headers=ptok(otok)).status_code == 404
    assert view(client, otok)["appointments"] == []
    err(client.post(f"{_API}/portal/appointments/{'0' * 8}-0000-4000-8000-{'0' * 12}/response", json=body, headers=ptok(tok)), 404, "not_found")
    fake.tables["portal_tokens"][0]["expires_at"] = "2020-01-01T00:00:00+00:00"
    assert client.post(path, json=body, headers=ptok(tok)).status_code == 404
    fake.tables["portal_tokens"][0]["expires_at"] = "2099-01-01T00:00:00+00:00"
    assert client.post(path, json=body, headers=ptok(tok)).status_code == 200
    fake.tables["portal_tokens"][0]["revoked_at"] = "2026-01-01T00:00:00+00:00"
    assert client.post(path, json=body, headers=ptok(tok)).status_code == 404
    assert client.get(f"{_API}/portal/appointments/{ap['id']}/calendar.ics", headers=ptok(tok)).status_code == 404
    assert client.get(f"{_API}/portal/appointments/{ap['id']}/calendar.ics").status_code == 404
    # a query token is not a token
    assert client.post(path + f"?token={tok}", json=body).status_code == 404


def test_stale_hash_changed_content_and_started(client, fake, w):
    ap = mk_ap(client, w, kind="diagnosis", net_amount="100", add_vat=True)
    tok = link(client, w)
    it = item(client, tok, ap["id"])
    # the work order's address (shown to the customer) changed after the page: refused, a fresh page works
    client.patch(f"{_API}/work-orders/{w['id']}", json={"address": "רחוב חדש 9"}, headers=hdr())
    err(client.post(f"{_API}/portal/appointments/{ap['id']}/response", json={"version": 1, "view_hash": it["view_hash"], "response": "confirm"},
                    headers=ptok(tok)), 409, "view_changed")
    fresh = item(client, tok, ap["id"])
    assert fresh["view_hash"] != it["view_hash"]
    # the customer's name too
    client.patch(f"{_API}/customers/{fake.tables['customers'][0]['id']}", json={"full_name": "שם אחר"}, headers=hdr())
    assert item(client, tok, ap["id"])["view_hash"] != fresh["view_hash"]
    # every figure and field is covered
    row = fake.tables["appointments"][0]
    base = item(client, tok, ap["id"])["view_hash"]
    for col, val in (("vat_rate", "17.00"), ("fee_total", "100.00"), ("net_amount", "90"), ("duration_minutes", 30), ("location", "x"), ("note", "y"),
                     ("kind", "work")):
        old = row[col]
        row[col] = val if col not in ("vat_rate", "fee_total", "net_amount") else __import__("decimal").Decimal(val)
        assert item(client, tok, ap["id"])["view_hash"] != base, col
        row[col] = old
    assert item(client, tok, ap["id"])["view_hash"] == base
    # a timestamp in another form is the same moment: no false mismatch
    for form in ("2030-01-01T10:00:00Z", "2030-01-01T12:00:00+02:00", "2030-01-01T10:00:00.000000+00:00", "2030-01-01 10:00:00+00"):
        row["starts_at"] = form
        h = item(client, tok, ap["id"])
        assert h["starts_at"] == "2030-01-01T10:00:00.000000Z", form
        row["starts_at"] = "2030-01-01T10:00:00Z"
        assert item(client, tok, ap["id"])["view_hash"] == h["view_hash"], form
    # started: no actions any more, a late response is refused
    row["starts_at"] = z(NOW - timedelta(minutes=5))
    assert item(client, tok, ap["id"])["actions"] == []
    err(client.post(f"{_API}/portal/appointments/{ap['id']}/response", json={"version": 1, "view_hash": base, "response": "other_time", "note": "x"},
                    headers=ptok(tok)), 409, "invalid_state")


def test_finished_work_order_takes_no_responses(client, fake, w):
    ap = mk_ap(client, w)
    tok = link(client, w)
    it = item(client, tok, ap["id"])
    assert client.post(f"{_API}/work-orders/{w['id']}/complete", headers=hdr()).status_code == 200
    assert item(client, tok, ap["id"])["actions"] == []
    err(client.post(f"{_API}/portal/appointments/{ap['id']}/response", json={"version": 1, "view_hash": it["view_hash"], "response": "confirm"},
                    headers=ptok(tok)), 409, "invalid_state")
    err(post(client, f"/appointments/{ap['id']}/reschedule", {"version": 1, "starts_at": z(at(6))}), 409, "conflict")
    assert change(client, ap, "cancel")["status"] == "cancelled"  # cancelling stays possible


def test_race_between_two_customer_responses(client, fake, w):
    ap = mk_ap(client, w)
    tok = link(client, w)
    it = item(client, tok, ap["id"])

    def other_tab(table, params):
        fake.before_patch = None
        fake.tables["appointments"][0].update(status="declined", version=2)

    fake.before_patch = other_tab
    err(client.post(f"{_API}/portal/appointments/{ap['id']}/response", json={"version": 1, "view_hash": it["view_hash"], "response": "confirm"},
                    headers=ptok(tok)), 409, "status_changed")
    assert fake.tables["appointments"][0]["status"] == "declined"


def test_portal_rate_limit_applies_to_appointment_routes(make_client):
    client = make_client(portal_rate_limit_per_minute=3)
    for _ in range(3):
        assert client.get(f"{_API}/portal/appointments/{'0' * 8}-0000-4000-8000-{'0' * 12}/calendar.ics", headers=ptok(secrets.token_urlsafe(32))).status_code == 404
    assert client.get(f"{_API}/portal/appointments/{'0' * 8}-0000-4000-8000-{'0' * 12}/calendar.ics", headers=ptok(secrets.token_urlsafe(32))).status_code == 429


# ---- the database-written timeline ----
def test_events_are_the_databases_and_use_israel_time(client, fake, w):
    year = NOW.year + 1
    summer = mk_ap(client, w, starts_at=z(datetime(year, 7, 10, 10, 0, tzinfo=timezone.utc)), kind="diagnosis", net_amount="100", add_vat=True)
    winter = mk_ap(client, w, starts_at=z(datetime(year, 1, 15, 10, 0, tzinfo=timezone.utc)))
    events = {e["source_reference"]: e for e in fake.tables["work_events"] if e["event_type"] == "appointment"}
    s, t = events[f"appointment {summer['id']} v1"], events[f"appointment {winter['id']} v1"]
    assert s["description"] == f'נקבע ביקור אבחון ל-10.07.{year} 13:00 (ממתין לאישור הלקוח). עלות ביקור 118.00 כולל מע"מ, לא מקוזזת ממחיר העבודה'
    assert t["description"] == f"נקבע ביקור לעבודה ל-15.01.{year} 12:00 (ממתין לאישור הלקוח)"
    assert s["source_type"] == "professional_confirmed" and s["created_by"] is None and s["visibility"] == "customer"
    # a professional cannot write one, by the API or the table
    assert EventType.appointment not in PROFESSIONAL_EVENT_TYPES and EventType.approval not in PROFESSIONAL_EVENT_TYPES
    assert post(client, f"/work-orders/{w['id']}/events", {"event_type": "appointment", "description": "x", "source_type": "original"}).status_code == 422


# ---- calendar files ----
def unfold(text):
    return text.replace("\r\n ", "")


ROW = {"id": "11111111-1111-4111-8111-111111111111", "starts_at": "2026-12-01T08:00:00+00:00", "duration_minutes": 90, "version": 1,
       "updated_at": "2026-11-30T07:30:15.123456+00:00", "status": "proposed", "kind": "diagnosis"}


def test_ics_structure_and_status():
    text = ics.render(ROW, "ביקור אבחון - דנה", "תל אביב")
    lines = text.split("\r\n")
    assert lines[0] == "BEGIN:VCALENDAR" and lines[-2:] == ["END:VCALENDAR", ""] and "\n" not in text.replace("\r\n", "")
    for want in ("VERSION:2.0", "METHOD:PUBLISH", "UID:appt-11111111-1111-4111-8111-111111111111@ma-sikamnoo", "SEQUENCE:0", "DTSTAMP:20261130T073015Z",
                 "DTSTART:20261201T080000Z", "DTEND:20261201T093000Z", "STATUS:TENTATIVE", "TRIGGER:-P1D", "TRIGGER:-PT3H"):
        assert want in lines, want
    assert text.count("BEGIN:VALARM") == 2 and text.count("ACTION:DISPLAY") == 2
    assert "STATUS:CONFIRMED" in ics.render({**ROW, "status": "confirmed", "version": 4}, "x", None) and "SEQUENCE:3" in ics.render({**ROW, "version": 4}, "x", None)
    gone = ics.render({**ROW, "status": "cancelled", "version": 5}, "x", "y")
    assert "STATUS:CANCELLED" in gone and "VALARM" not in gone and "SEQUENCE:4" in gone
    assert "LOCATION" not in ics.render(ROW, "x", None)
    # the same event keeps its UID and the sequence grows with every version
    seqs = [int(next(l for l in ics.render({**ROW, "version": v}, "x", None).split("\r\n") if l.startswith("SEQUENCE:"))[9:]) for v in (1, 2, 3, 9)]
    assert seqs == [0, 1, 2, 8]
    # DTEND over midnight and a non-UTC input
    late = ics.render({**ROW, "starts_at": "2026-12-01T23:30:00+02:00", "duration_minutes": 720}, "x", None)
    assert "DTSTART:20261201T213000Z" in late and "DTEND:20261202T093000Z" in late
    with pytest.raises(ValueError):
        ics.render({**ROW, "starts_at": "2026-12-01T08:00:00"}, "x", None)
    with pytest.raises(ValueError):
        ics.render({**ROW, "id": "not-a-uuid"}, "x", None)


def test_ics_escaping_folding_and_injection():
    assert ics.text("a\\b;c,d\ne") == "a\\\\b\\;c\\,d\\ne"
    assert ics.text("a\r\nb\rc") == "a\\nb\\nc"
    assert ics.text("a\x00b\x07c\x1bd\x7fe f\u0085g\th") == "abcdefgh"
    evil = "דנה\r\nEND:VEVENT\r\nBEGIN:VEVENT\r\nATTENDEE:mailto:x@evil.test\nTRIGGER:-P9D;X=1,\r\n\x00"
    out = ics.render(ROW, "פגישה - " + evil, "רחוב\r\nSTATUS:CANCELLED")
    lines = unfold(out).split("\r\n")
    assert lines.count("BEGIN:VEVENT") == 1 and lines.count("END:VEVENT") == 1 and not any(l.startswith(("ATTENDEE", "TRIGGER:-P9D")) for l in lines)
    assert lines.count("STATUS:TENTATIVE") == 1 and "STATUS:CANCELLED" not in lines
    assert [l.split(":")[0] for l in lines if l.startswith(("SUMMARY", "LOCATION"))] == ["SUMMARY", "LOCATION"]
    assert "\r" not in out.replace("\r\n", "") and "\x00" not in out
    # folding: at most 75 octets a line, no character cut in the middle, nothing lost
    long = "שלום עולם " * 40 + "😀" * 30 + "a;b,c\\d"
    folded = ics.render(ROW, long, "כתובת " * 30)
    for physical in folded.split("\r\n"):
        assert len(physical.encode("utf-8")) <= 75 and physical.encode("utf-8").decode("utf-8") == physical
    assert any(l.startswith(" ") for l in folded.split("\r\n"))
    summary = next(l for l in unfold(folded).split("\r\n") if l.startswith("SUMMARY:"))
    assert summary == "SUMMARY:" + ics.text(long)
    # fold is exact at the boundary
    assert ics.fold("x" * 75) == "x" * 75 and ics.fold("x" * 76) == "x" * 75 + "\r\n x" and ics.fold("x" * 75 + "é") == "x" * 75 + "\r\n é"
    assert ics.fold("x" * 74 + "é") == "x" * 74 + "\r\n é"


def test_ics_endpoints(client, fake, w):
    ap = mk_ap(client, w, kind="diagnosis", net_amount="100", add_vat=True, note="<script>x</script>")
    tok = link(client, w)
    cust = fake.tables["customers"][0]
    client.patch(f"{_API}/customers/{cust['id']}", json={"full_name": "דנה; כהן, \\ 'x'"}, headers=hdr())
    client.put(f"{_API}/profile", json={"full_name": "ישראל ישראלי", "business_name": "אינסטלציה בע\"מ"}, headers=hdr())
    mine = client.get(f"{_API}/appointments/{ap['id']}/calendar.ics", headers=hdr())
    theirs = client.get(f"{_API}/portal/appointments/{ap['id']}/calendar.ics", headers=ptok(tok))
    for r in (mine, theirs):
        assert r.status_code == 200 and r.headers["content-type"] == "text/calendar; charset=utf-8"
        assert r.headers["content-disposition"] == 'attachment; filename="appointment.ics"' and r.headers["cache-control"] == "no-store"
        t = unfold(r.text)
        assert "\r\n" in r.text and f"UID:appt-{ap['id']}@ma-sikamnoo" in t and "STATUS:TENTATIVE" in t and t.count("BEGIN:VALARM") == 2
        assert "118.00" not in t and "100.00" not in t and "<script>" not in t and tok not in t and "http" not in t and sha(tok) not in t
        assert "LOCATION:רחוב הרצל 1\\, תל אביב" in t
    assert "SUMMARY:ביקור אבחון - דנה\\; כהן\\, \\\\ 'x' 050-123-4567" in unfold(mine.text)
    assert "SUMMARY:ביקור אבחון - אינסטלציה בע\"מ" in unfold(theirs.text) and "050-123-4567" not in theirs.text and "דנה" not in theirs.text
    # without a business name the customer sees the professional's name
    client.put(f"{_API}/profile", json={"full_name": "ישראל ישראלי", "business_name": None}, headers=hdr())
    assert "SUMMARY:ביקור אבחון - ישראל ישראלי" in unfold(client.get(f"{_API}/portal/appointments/{ap['id']}/calendar.ics", headers=ptok(tok)).text)
    # the file follows the appointment: version and time
    out = resched(client, ap, at(6))
    t = unfold(client.get(f"{_API}/appointments/{ap['id']}/calendar.ics", headers=hdr()).text)
    assert "SEQUENCE:1" in t and f"DTSTART:{at(6).strftime('%Y%m%dT%H%M%SZ')}" in t and out["version"] == 2
    err(client.get(f"{_API}/appointments/{ap['id']}/calendar.ics", headers=hdr(B)), 404, "not_found")
    err(client.get(f"{_API}/appointments/{ap['id']}/calendar.ics"), 401, "unauthorized")
    assert client.get(f"{_API}/appointments/{ap['id']}/calendar.ics", headers=ptok(tok)).status_code == 401  # a portal token is not a login


# ---- the story ----
def test_shared_appointment_story_offline(client, fake):
    def check(r, status, step):
        assert r.status_code == status, f"{step}: expected {status}, got {r.status_code}"
        return r.json() if r.content and r.headers.get("content-type", "").startswith("application/json") else None

    w = open_wo(client)
    appointment_story(client, hdr(), hdr(B), w["id"], check)
    assert fake.tables["work_agreements"][0]["total_amount"] == 1000


# ---- round 2 review fixes ----
EXTREME = ("9999-12-31T00:00:00Z", "0001-01-01T00:00:00+14:00", "9999-12-31T23:59:59-14:00", "0001-01-01T00:00:00Z", "9999-12-31T00:00:00-14:00")


def test_extreme_times_are_422_never_500(client, fake, w):
    ap = mk_ap(client, w)
    tok = link(client, w)
    it = item(client, tok, ap["id"])
    for x in EXTREME:
        for q in ({"from": x}, {"from": "2030-01-01T00:00:00Z", "to": x}, {"from": x, "to": x}):
            r = client.get(f"{_API}/appointments", params=q, headers=hdr())
            assert r.status_code == 422, (q, r.status_code)  # years outside 2000-2100 are refused (glibc strftime also does not pad year 1)
        for r in (post(client, f"/work-orders/{w['id']}/appointments", {"kind": "work", "starts_at": x}),
                  post(client, f"/appointments/{ap['id']}/reschedule", {"version": 1, "starts_at": x}),
                  client.post(f"{_API}/portal/appointments/{ap['id']}/response", headers=ptok(tok),
                              json={"version": 1, "view_hash": it["view_hash"], "response": "other_time", "requested_starts_at": x})):
            assert r.status_code == 422, (x, r.text)
    assert fake.tables["appointments"][0]["version"] == 1


def test_whole_minutes_only(client, fake, w):
    ap = mk_ap(client, w)
    tok = link(client, w)
    it = item(client, tok, ap["id"])
    for s in (z(at() + timedelta(seconds=30)), z(at() + timedelta(milliseconds=500)), z(at() + timedelta(microseconds=1))):
        assert post(client, f"/work-orders/{w['id']}/appointments", {"kind": "work", "starts_at": s}).status_code == 422, s
        assert post(client, f"/appointments/{ap['id']}/reschedule", {"version": 1, "starts_at": s}).status_code == 422, s
        assert client.post(f"{_API}/portal/appointments/{ap['id']}/response", headers=ptok(tok),
                           json={"version": 1, "view_hash": it["view_hash"], "response": "other_time", "requested_starts_at": s}).status_code == 422, s
    mk_ap(client, w, starts_at=z(at()).replace("Z", ".000Z"))
    assert fake.tables["appointments"][0]["version"] == 1


def test_same_time_reschedule_is_no_change(client, fake, w):
    ap = mk_ap(client, w)
    err(post(client, f"/appointments/{ap['id']}/reschedule", {"version": 1, "starts_at": ap["starts_at"]}), 409, "no_change")
    other_form = at().astimezone(timezone(timedelta(hours=2))).isoformat()  # the same moment in another offset
    err(post(client, f"/appointments/{ap['id']}/reschedule", {"version": 1, "starts_at": other_form}), 409, "no_change")
    assert fake.tables["appointments"][0]["version"] == 1


def test_timeline_wording_author_and_reserved_reference(client, fake, w):
    ap = mk_ap(client, w, kind="diagnosis", net_amount="100", add_vat=True)
    tok = link(client, w)
    respond(client, tok, item(client, tok, ap["id"]), "confirm", note="הערה פרטית של הלקוח")
    ap = fake.tables["appointments"][0] | {"version": 2}
    ap = change(client, ap, "reschedule", starts_at=z(at(minutes=20)))     # later, inside the window: delayed
    ap = change(client, ap, "reschedule", starts_at=z(at(minutes=10)))     # earlier, still inside the window: rescheduled, no approval
    assert ap["status"] == "confirmed"
    evs = [e for e in fake.tables["work_events"] if e["event_type"] == "appointment"]
    assert len(evs) == 4
    assert "התעכב מ-" in evs[2]["description"] and evs[3]["description"].startswith("מועד ביקור אבחון עודכן מ-")
    assert "בתוך חצי שעה מהמועד שאושר, ללא אישור חדש" in evs[3]["description"] and "ממתין" not in evs[3]["description"]
    assert evs[1]["description"].endswith('. עלות ביקור 118.00 כולל מע"מ, לא מקוזזת ממחיר העבודה') and evs[1]["description"].startswith("הלקוח אישר")
    assert "הערה פרטית" not in str(evs)
    assert fake.tables["appointment_events"][1]["note"] == "הערה פרטית של הלקוח"
    authors = [e["author"] for e in view(client, tok)["events"] if e["event_type"] == "appointment"]
    assert authors == ["professional", "customer", "professional", "professional"]
    for ref in ("appointment x", "Appointment 1"):
        assert post(client, f"/work-orders/{w['id']}/events", {"event_type": "new_finding", "description": "x", "source_type": "original", "source_reference": ref}).status_code == 422
