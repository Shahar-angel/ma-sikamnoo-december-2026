"""Tester round: the customer gives ONE approve / decline for everything that waits on a job (visit, estimate, permission, addition).
Every diagnosis path (a-g of docs/TESTER_ROUND_2.md), as the professional and as the customer."""
from datetime import timedelta

import pytest

from tests.conftest import hdr
from tests.helpers import API, link, open_wo, post, ptok, view
from tests.test_auth import err
from tests.test_appointments import NOW, at, mk_ap, z
from tests.helpers import mk, submit

ITEMS = [{"kind": "part", "description": "ברז", "amount": "200.00"}]


def estimate(client, w, **over):
    return submit(client, "agreements", mk(client, w, "agreements", **{"total_amount": None, "items": ITEMS, "add_vat": True, **over}))


def request_of(client, token):
    return view(client, token)["request"]


def answer(client, token, decision="approved", expect=200, req=None):
    r = client.post(f"{API}/portal/answer", json={"decision": decision, "hash": (req or request_of(client, token))["hash"]}, headers=ptok(token))
    assert r.status_code == expect, r.text
    return r.json()


def owner_request(client, w):
    return client.get(f"{API}/work-orders/{w['id']}/request", headers=hdr()).json()


def kinds(req):
    return [p["type"] for p in req["parts"]]


def statuses(fake):
    t = fake.tables
    return [a["status"] for a in t["appointments"]], [a["status"] for a in t["work_agreements"]]


@pytest.mark.parametrize("decision,visit,agreement", [("approved", "confirmed", "approved"), ("rejected", "declined", "rejected")])
def test_visit_and_estimate_are_one_request(client, fake, decision, visit, agreement):  # path b (and d)
    w = open_wo(client)
    mk_ap(client, w, kind="diagnosis", net_amount="100", add_vat=True)
    estimate(client, w)
    tok = link(client, w)
    req = request_of(client, tok)
    assert kinds(req) == ["appointment", "agreement"] and not req["expired"] and not req["estimate_after_diagnosis"]
    pro = owner_request(client, w)
    assert kinds(pro) == ["appointment", "agreement"] and pro["parts"][0]["fee"]["total"] == "118.00" and pro["parts"][1]["total_amount"] == "236.00"
    assert answer(client, tok, decision) == {"decision": decision, "recorded": True}
    assert statuses(fake) == ([visit], [agreement])
    assert view(client, tok)["request"] is None and owner_request(client, w)["parts"] == []
    answer(client, tok, decision, 409, req)  # a double press: nothing twice
    assert len(fake.tables["approvals"]) == 1 and len([e for e in fake.tables["work_events"] if e["event_type"] == "approval"]) == 1


def test_diagnosis_alone_says_the_estimate_comes_after(client, fake):  # path a, free and paid
    for extra in ({}, {"net_amount": "100", "add_vat": True}):
        w = open_wo(client)
        mk_ap(client, w, kind="diagnosis", **extra)
        tok = link(client, w)
        req = request_of(client, tok)
        assert kinds(req) == ["appointment"] and req["estimate_after_diagnosis"]
        answer(client, tok)


def test_after_the_diagnosis_the_estimate_and_work_visit_are_one_request(client, fake):  # paths c, e, f
    w = open_wo(client)
    d = mk_ap(client, w, kind="diagnosis", net_amount="100", add_vat=True)
    tok = link(client, w)
    answer(client, tok)
    estimate(client, w)
    assert kinds(request_of(client, tok)) == ["agreement"]  # the approved visit is not asked again
    mk_ap(client, w, starts_at=z(at(9)))
    assert kinds(request_of(client, tok)) == ["appointment", "agreement"]
    answer(client, tok, "rejected")
    assert fake.tables["appointments"][0]["id"] == d["id"] and statuses(fake) == (["confirmed", "declined"], ["rejected"])  # e: the diagnosis stays
    assert fake.tables["appointments"][0]["fee_total"] is not None


def test_moving_an_approved_visit_asks_only_about_the_time(client, fake):  # path f
    w = open_wo(client)
    d = mk_ap(client, w)
    estimate(client, w)
    tok = link(client, w)
    answer(client, tok)
    ok(post(client, f"/appointments/{d['id']}/reschedule", {"version": 2, "starts_at": z(at(20))}))
    assert kinds(request_of(client, tok)) == ["appointment"]
    assert statuses(fake) == (["proposed"], ["approved"])


def test_cancelling_one_part_leaves_the_other(client, fake):  # path g
    w = open_wo(client)
    d = mk_ap(client, w)
    a = estimate(client, w)
    tok = link(client, w)
    old = request_of(client, tok)
    ok(post(client, f"/appointments/{d['id']}/cancel", {"version": 1}))
    answer(client, tok, "approved", 409, old)
    assert kinds(request_of(client, tok)) == ["agreement"]
    assert statuses(fake) == (["cancelled"], ["pending"])
    w2 = open_wo(client)
    mk_ap(client, w2)
    b = estimate(client, w2)
    tok2 = link(client, w2)
    ok(post(client, f"/agreements/{b['id']}/withdraw", {"version": b["version"]}))
    assert kinds(request_of(client, tok2)) == ["appointment"]
    assert a["id"]


def test_something_changed_in_between_records_nothing(client, fake):
    w = open_wo(client)
    mk_ap(client, w)
    estimate(client, w)
    tok = link(client, w)
    old = request_of(client, tok)
    submit(client, "changes", mk(client, w, "changes"))  # a third thing starts waiting
    err(client.post(f"{API}/portal/answer", json={"decision": "approved", "hash": old["hash"]}, headers=ptok(tok)), 409, "view_changed")
    assert statuses(fake) == (["proposed"], ["pending"]) and not fake.tables["approvals"]
    answer(client, tok)
    assert statuses(fake) == (["confirmed"], ["approved"]) and fake.tables["change_requests"][0]["status"] == "approved"


def test_a_race_inside_the_database_records_none_of_the_parts(client, fake):
    w = open_wo(client)
    mk_ap(client, w)
    estimate(client, w)
    tok = link(client, w)
    req = request_of(client, tok)
    real = fake.upd_appointments

    def moved(new, old, role):  # the visit changes between the estimate's approval and its own update
        raise __import__("tests.fake_supabase", fromlist=["Err"]).Err(400, "P0001")
    fake.upd_appointments = moved
    answer(client, tok, "approved", 409, req)
    fake.upd_appointments = real
    assert statuses(fake) == (["proposed"], ["pending"]) and not fake.tables["approvals"]


def test_a_passed_visit_time_cannot_be_approved_and_the_estimate_is_not_lost(client, fake):
    w = open_wo(client)
    d = mk_ap(client, w)
    estimate(client, w)
    tok = link(client, w)
    fake.tables["appointments"][0]["starts_at"] = z(NOW - timedelta(minutes=5))
    req = request_of(client, tok)
    assert req["expired"] and owner_request(client, w)["expired"]
    for decision in ("approved", "rejected"):
        err(client.post(f"{API}/portal/answer", json={"decision": decision, "hash": req["hash"]}, headers=ptok(tok)), 409, "time_passed")
    assert statuses(fake) == (["proposed"], ["pending"])
    ok(post(client, f"/appointments/{d['id']}/reschedule", {"version": 1, "starts_at": z(at(5))}))
    answer(client, tok)
    assert statuses(fake) == (["confirmed"], ["approved"])


def test_the_old_one_part_routes_cannot_answer_a_piece_of_a_request(client, fake):
    w = open_wo(client)
    mk_ap(client, w)
    estimate(client, w)
    tok = link(client, w)
    v = view(client, tok)
    a, p = v["agreements"][0], v["appointments"][0]
    err(client.post(f"{API}/portal/decisions", headers=ptok(tok), json={"type": "agreement", "id": a["id"], "version": a["version"], "decision": "approved", "view_hash": a["view_hash"]}), 409, "whole_request")
    err(client.post(f"{API}/portal/appointments/{p['id']}/response", headers=ptok(tok), json={"version": 1, "view_hash": p["view_hash"], "response": "confirm"}), 409, "whole_request")
    assert statuses(fake) == (["proposed"], ["pending"]) and not fake.tables["approvals"]


def test_another_owner_and_bad_input(client, fake):
    w = open_wo(client)
    mk_ap(client, w)
    tok = link(client, w)
    from tests.conftest import B
    err(client.get(f"{API}/work-orders/{w['id']}/request", headers=hdr(B)), 404, "not_found")
    assert client.get(f"{API}/work-orders/{w['id']}/request").status_code == 401
    for body in ({}, {"decision": "approved"}, {"decision": "maybe", "hash": "0" * 64}, {"decision": "approved", "hash": "zz"}, {"decision": "approved", "hash": "0" * 64, "note": "x"}):
        assert client.post(f"{API}/portal/answer", json=body, headers=ptok(tok)).status_code == 422, body
    assert client.post(f"{API}/portal/answer", json={"decision": "approved", "hash": "0" * 64}).status_code == 404


def ok(r):
    assert r.status_code < 300, r.text
    return r.json()


def test_one_answer_is_one_news_item_until_something_new_is_sent(client, fake):
    w = open_wo(client)
    d = mk_ap(client, w)
    estimate(client, w)
    tok = link(client, w)
    answer(client, tok, "rejected")
    news = client.get(f"{API}/customer-news", headers=hdr()).json()["items"]
    assert [(n["text"], n["needs_action"]) for n in news] == [("הלקוח לא אישר: המועד וההצעה", True)], news
    mk_ap(client, w, starts_at=d["starts_at"])  # "תיקון ושליחה שוב": the visit carried over as it was
    after = client.get(f"{API}/customer-news", headers=hdr()).json()["items"]
    assert [(n["handled"], n["needs_action"]) for n in after] in ([(True, False)], [])
    assert kinds(request_of(client, tok)) == ["appointment"]
