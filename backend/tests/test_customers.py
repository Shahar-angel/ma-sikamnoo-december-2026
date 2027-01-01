"""Customer search and the customer card. The database function itself is attacked in supabase/tests/db.test.mjs."""
import uuid
from datetime import datetime, timedelta, timezone

import pytest

from tests.appointment_flow import z
from tests.conftest import A, B, hdr
from tests.customer_flow import customer_story
from tests.helpers import API, decide, link, mk, open_wo, post, submit, view
from tests.test_api import mk_customer, mk_wo
from tests.test_auth import err


def search(client, q, who=A, expect=200):
    r = client.get(f"{API}/customers", params={"q": q}, headers=hdr(who))
    assert r.status_code == expect, r.text
    return r.json()["items"] if expect == 200 else r


def names(client, q, who=A):
    return [c["full_name"] for c in search(client, q, who)]


@pytest.fixture
def book(client):
    for n, p, a in (("דנה כהן", "050-123-4567", "הרצל 1, תל אביב"), ("Dana Levi", "052-999-8888", "Main St 5"),
                    ("100% דנה", "03-555-1234", "x"), ("a_b", "03-555-1235", "y"), ("axb", "03-555-1236", "z"),
                    ("x\\y", "03-555-1237", "w"), ("xay", "03-555-1238", "v")):
        mk_customer(client, full_name=n, phone=p, address=a)


def test_search_matrix(client, book):
    assert set(names(client, "דנה")) == {"דנה כהן", "100% דנה"}
    assert names(client, "הרצל") == ["דנה כהן"]  # address
    assert names(client, "DANA") == names(client, "dana") == ["Dana Levi"]  # case-insensitive
    assert names(client, "levi") == ["Dana Levi"]
    for q in ("0501234", "050-123", "050 123 45", "(050)1234567", "+050-123-4567", "050-123-4567"):  # any phone format
        assert names(client, q) == ["דנה כהן"], q
    assert names(client, "999-88") == ["Dana Levi"] and names(client, "9998888") == ["Dana Levi"]
    assert names(client, "  דנה כהן  ") == ["דנה כהן"]  # trimmed
    assert names(client, "אין כזה") == []


def test_wildcards_and_filter_syntax_are_literal(client, book, fake):
    assert names(client, "0%") == ["100% דנה"] and names(client, "%%") == []
    assert names(client, "a_") == ["a_b"] and names(client, "x\\") == ["x\\y"]
    assert names(client, "__") == [] and names(client, "\\\\") == []
    for q in ("a,b", "or=(id.eq.1)", "))", "((", "**", "x),or(id.neq.0", "a.b", "id=eq.1&select=*", "'; drop table customers;--", "<b>דנה</b>"):
        assert search(client, q) == [], q  # nothing matches, and above all not everything
    for q in (")", "(", "*"):
        search(client, q, expect=422)  # one character is below the minimum
    # the text is only ever one JSON argument of the function, never a part of any filter string
    calls = [(p, b) for m, t, p, b, h in fake.log if t == "rpc/search_customers"]
    assert calls and all(p == {} and set(b) == {"p_q"} for p, b in calls)
    assert not any("or" in p or "and" in p for m, t, p, b, h in fake.log if t == "customers")


@pytest.mark.parametrize("q", ["", " ", "a", " a ", "x" * 61, "ab\ncd", "ab\x00", "ab\tcd", "\x7fab", "  ", "ab\r"])
def test_search_length_and_control_characters_are_422(client, q):
    err(search(client, q, expect=422), 422, "validation_error")


def test_search_boundaries_pass(client):
    mk_customer(client, full_name="ab")
    assert names(client, "ab") == ["ab"] and search(client, "x" * 60) == []


def test_search_is_scoped_to_the_callers_customers(client):
    mk_customer(client, who=A, full_name="דנה כהן", phone="050-123-4567")
    mk_customer(client, who=B, full_name="דנה כהן", phone="050-123-4567")
    a, b = search(client, "דנה"), search(client, "050-123", B)
    assert len(a) == len(b) == 1 and a[0]["id"] != b[0]["id"]
    assert search(client, "דנה", str(uuid.uuid4())) == []
    assert client.get(f"{API}/customers", params={"q": "דנה"}).status_code == 401


def test_search_order_active_first_then_recent_and_limit(client):
    cs = [mk_customer(client, full_name=f"לקוח {i:02}") for i in range(12)]
    idle = search(client, "לקוח")
    assert len(idle) == 10 and all(c["active_work_order"] is None for c in idle)
    w = open_wo_for(client, cs[5])
    done = open_wo_for(client, cs[3])
    assert post(client, f"/work-orders/{done['id']}/complete").status_code == 200  # completed is not active
    hits = search(client, "לקוח")
    assert len(hits) == 10
    assert hits[0]["id"] == cs[5]["id"] and hits[0]["active_work_order"] == {"id": w["id"], "title": "תיקון ברז", "status": "open", "next_visit_at": None}
    assert hits[1]["id"] == cs[3]["id"] and hits[1]["active_work_order"] is None  # most recent activity next
    assert set(hits[0]) == {"id", "full_name", "phone", "address", "active_work_order"}


def open_wo_for(client, cust, who=A):
    w = mk_wo(client, cust["id"], who)
    r = client.patch(f"{API}/work-orders/{w['id']}", json={"status": "open"}, headers=hdr(who))
    assert r.status_code == 200
    return r.json()


def test_listing_without_q_is_unchanged(client):
    mk_customer(client)
    body = client.get(f"{API}/customers", headers=hdr()).json()
    assert body["limit"] == 50 and body["offset"] == 0 and body["items"][0]["email"] is None


# ---- the card ----
def card(client, c, who=A, expect=200):
    r = client.get(f"{API}/customers/{c['id']}/summary", headers=hdr(who))
    assert r.status_code == expect, r.text
    return r.json()


def test_card_without_work(client):
    c = mk_customer(client)
    assert card(client, c) == {"customer": {"full_name": "דנה כהן", "phone": "050-123-4567", "email": None, "address": "רחוב הרצל 1, תל אביב"},
                               "current_work": None, "previous_count": 0}
    err(client.get(f"{API}/customers/{c['id']}/summary", headers=hdr(B)), 404, "not_found")
    assert client.get(f"{API}/customers/{c['id']}/summary").status_code == 401


def test_card_current_is_the_newest_not_closed_and_previous_have_no_amounts(client, fake):
    c = mk_customer(client)
    old = open_wo_for(client, c)
    submit(client, "agreements", mk(client, old, "agreements", total_amount="7777.00"))
    tok = link(client, old)
    assert decide(client, tok, "agreement", view(client, tok)["agreements"][0]).status_code == 200
    fake.by_id("work_orders", old["id"])["status"] = "closed"
    cur = open_wo_for(client, c)
    newest = open_wo_for(client, c)
    fake.by_id("work_orders", newest["id"])["status"] = "closed"
    r = card(client, c)
    assert r["current_work"]["id"] == cur["id"] and r["current_work"]["status"] == "open" and r["previous_count"] == 2
    assert r["current_work"]["agreed_total"] == "0.00" and "7777" not in str(r)
    assert set(r["current_work"]) == {"id", "title", "status", "pending", "next_appointment", "agreed_total", "pending_total", "additions", "missing"}
    fake.by_id("work_orders", cur["id"])["status"] = "closed"
    assert card(client, c)["current_work"] is None and card(client, c)["previous_count"] == 3


def test_card_pending_codes_next_appointment_and_total(client, monkeypatch):
    monkeypatch.setattr("app.services.portal._alone", lambda *a: None)  # this test answers one part at a time (test_one_answer covers the whole request)
    c = mk_customer(client)
    w = open_wo_for(client, c)
    assert card(client, c)["current_work"]["pending"] == []
    ag = submit(client, "agreements", mk(client, w, "agreements", total_amount="500.00"))
    r = card(client, c)["current_work"]
    assert r["pending"] == ["awaiting_customer"] and r["agreed_total"] == "0.00"
    tok = link(client, w)
    assert decide(client, tok, "agreement", view(client, tok)["agreements"][0]).status_code == 200
    assert card(client, c)["current_work"]["pending"] == [] and card(client, c)["current_work"]["agreed_total"] == "500.00"
    at = datetime.now(timezone.utc).replace(second=0, microsecond=0) + timedelta(days=2)
    ap = post(client, f"/work-orders/{w['id']}/appointments", {"kind": "work", "starts_at": z(at + timedelta(days=1))}).json()
    r = card(client, c)["current_work"]
    assert r["pending"] == ["appointment_awaiting_answer"] and r["next_appointment"]["kind"] == "work" and r["next_appointment"]["status"] == "proposed"
    assert set(r["next_appointment"]) == {"id", "starts_at", "kind", "status"}
    # a pre-approved change leaves the customer an unseen update
    perm = post(client, f"/work-orders/{w['id']}/permissions", {"maximum_amount": "300.00", "permitted_scope": "צנרת"}).json()
    assert ag and perm
    submit(client, "permissions", perm)
    assert decide(client, tok, "permission", next(p for p in view(client, tok)["permissions"]))
    ch = post(client, f"/work-orders/{w['id']}/changes", {"description": "תוספת", "net_amount": "50"}).json()
    assert post(client, f"/changes/{ch['id']}/apply-permission", {"permission_id": perm["id"], "version": ch["version"], "scope_confirmed": True}).json() == {"applied": True}
    r = card(client, c)["current_work"]
    assert r["pending"] == ["appointment_awaiting_answer", "unseen_update"] and r["agreed_total"] == "550.00"
    assert ap


def test_card_queries_are_a_fixed_small_number(client, fake):
    c = mk_customer(client)
    for _ in range(3):
        open_wo_for(client, c)
    fake.log.clear()
    card(client, c)
    assert len([1 for m, t, *_ in fake.log if t != "auth/v1/.well-known/jwks.json"]) <= 17  # 5 of them: missing() of the current job


def test_shared_customer_story_offline(client):
    def check(r, status, step):
        assert r.status_code == status, f"{step}: expected {status}, got {r.status_code}"
        return r.json() if r.content else None

    customer_story(client, hdr(), hdr(B), check, "tagA1")


def test_lists_carry_the_next_visit_so_the_screen_can_say_no_date(client):
    c = mk_customer(client, full_name="אלדד כהן")
    assert client.get(f"{API}/customers", headers=hdr()).json()["items"][0]["active_work_order"] is None
    w = open_wo_for(client, c)
    for items in (client.get(f"{API}/customers", headers=hdr()).json()["items"], search(client, "אלדד")):
        a = next(i for i in items if i["id"] == c["id"])["active_work_order"]
        assert a["id"] == w["id"] and a["next_visit_at"] is None  # an open job and no visit: "אין מועד"
    when = (datetime.now(timezone.utc) + timedelta(days=2)).replace(second=0, microsecond=0)
    assert post(client, f"/work-orders/{w['id']}/appointments", {"kind": "diagnosis", "starts_at": when.isoformat()}).status_code == 201
    for items in (client.get(f"{API}/customers", headers=hdr()).json()["items"], search(client, "אלדד")):
        got = next(i for i in items if i["id"] == c["id"])["active_work_order"]["next_visit_at"]
        assert datetime.fromisoformat(got.replace("Z", "+00:00")) == when
