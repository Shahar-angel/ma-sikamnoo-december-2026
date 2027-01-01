"""Round 2 findings: M1 (approval must carry what was shown, checked against the locked rows) and
M2 (PostgREST cuts a response at 1000 rows: queries filter in the query and page until exhausted, fail closed above the cap)."""
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

import app.services.portal as portal
from tests.conftest import A, hdr
from tests.fake_supabase import MAX_ROWS
from tests.helpers import API, decide, link, mk, open_wo, post, ptok, submit, view
from tests.test_auth import err
from tests.test_portal import scenario


@pytest.fixture(autouse=True)
def one_part_routes(monkeypatch):
    """These tests answer one part at a time; the guard that forbids it while more waits has its own tests (test_one_answer)."""
    monkeypatch.setattr("app.services.portal._alone", lambda *a: None)

T0 = datetime(2026, 1, 1, tzinfo=timezone.utc)


# ---- M1 ----
def test_decision_sends_exactly_what_was_hashed(client, fake):
    w, a, p, c, tok = scenario(client)
    v = view(client, tok)
    assert decide(client, tok, "agreement", v["agreements"][0]).status_code == 200
    body = next(e[3] for e in fake.log if e[0] == "POST" and e[1] == "approvals")
    assert set(body["snapshot"]) == {"work_order", "customer", "agreed_total"}
    assert {k: x for k, x in body["snapshot"]["work_order"].items() if k != "description"} == {k: x for k, x in v["work_order"].items() if k != "in_progress"} and {k: x for k, x in body["snapshot"]["customer"].items() if k != "phone"} == v["customer"]  # the hash still covers the phone (G-28)
    assert body["snapshot"]["agreed_total"] == v["agreed_total"] == "0.00"
    assert fake.tables["approvals"][0]["snapshot"]["agreed_total"] == "0.00"  # the database stores it with the target


@pytest.mark.parametrize("table,field,value", [("customers", "phone", "03-999-9999"), ("customers", "full_name", "אחר"),
                                               ("customers", "address", "כתובת אחרת"), ("work_orders", "title", "כותרת אחרת"),
                                               ("work_orders", "description", "תיאור אחר"), ("work_orders", "address", "רחוב אחר 9")])
def test_edit_between_load_and_insert_is_409_and_records_nothing(client, fake, monkeypatch, table, field, value):
    w, a, p, c, tok = scenario(client)
    item = view(client, tok)["agreements"][0]
    real = portal._load

    async def load_then_edit(sv, t):
        v = await real(sv, t)  # the hash was computed from this
        fake.tables[table][0][field] = value  # an edit lands before the insert
        return v
    monkeypatch.setattr(portal, "_load", load_then_edit)
    err(decide(client, tok, "agreement", item), 409, "conflict")
    monkeypatch.setattr(portal, "_load", real)
    assert not fake.tables["approvals"] and fake.tables["work_agreements"][0]["status"] == "pending"
    assert not [e for e in fake.tables["work_events"] if e["event_type"] == "approval"]
    assert decide(client, tok, "agreement", view(client, tok)["agreements"][0]).status_code == 200  # a fresh view works


def test_agreed_total_change_between_load_and_insert_is_409(client, fake, monkeypatch):
    w, a, p, c, tok = scenario(client)
    v = view(client, tok)
    assert decide(client, tok, "agreement", v["agreements"][0]).status_code == 200
    item = view(client, tok)["changes"][0]
    other = submit(client, "changes", mk(client, w, "changes", additional_amount="5.00"))
    real = portal._load

    async def load_then_approve_other(sv, t):
        v = await real(sv, t)
        next(x for x in fake.tables["change_requests"] if x["id"] == other["id"]).update(status="approved")  # the total moves
        return v
    monkeypatch.setattr(portal, "_load", load_then_approve_other)
    err(decide(client, tok, "change_request", item), 409, "conflict")
    assert len(fake.tables["approvals"]) == 1


def test_snapshot_missing_or_wrong_is_refused_by_the_database(client, fake):
    w, a, p, c, tok = scenario(client)
    ag = fake.tables["work_agreements"][0]
    row = {"owner_id": A, "work_order_id": w["id"], "agreement_id": ag["id"], "approval_type": "agreement", "decision": "approved",
           "customer_identity_reference": "x", "request_version": ag["version"]}
    sv = client.app.state.sb.service()
    import asyncio
    for snap in ({}, {"work_order": {}}, None):
        extra = {} if snap is None else {"snapshot": snap}
        with pytest.raises(Exception):
            asyncio.run(sv.insert("approvals", {**row, **extra}))
    assert not fake.tables["approvals"]


# ---- M2 ----
def row(wo, i, status, table="change_requests", amount="1.00", **kw):
    base = {"id": str(uuid.uuid4()), "owner_id": A, "work_order_id": wo, "status": status, "version": 1,
            "created_at": (T0 + timedelta(seconds=i)).isoformat(), "updated_at": (T0 + timedelta(seconds=i)).isoformat()}
    if table == "change_requests":
        base |= {"description": f"שינוי {i}", "additional_amount": Decimal(amount), "additional_time": None, "covered_by_permission_id": None}
    return {**base, **kw}


def fill(fake, wo, n_approved, n_hidden=0, n_pending=0):
    rows = fake.tables["change_requests"]
    rows += [row(wo, i, "approved") for i in range(n_approved)]
    rows += [row(wo, 10_000 + i, "cancelled") for i in range(n_hidden)]
    rows += [row(wo, 20_000 + i, "pending", amount="2.00") for i in range(n_pending)]


def test_fake_cuts_a_response_at_1000_rows(client, fake):
    w = open_wo(client)
    fill(fake, w["id"], 1500)
    sv = client.app.state.sb.service()
    import asyncio
    assert len(asyncio.run(sv.select("change_requests", {"limit": "5000"}))) == MAX_ROWS
    assert len(asyncio.run(sv.select("change_requests", {}))) == MAX_ROWS


def test_summary_counts_every_row_beyond_1000(client, fake):
    w = open_wo(client)
    fill(fake, w["id"], 1500, n_hidden=300, n_pending=3)
    s = client.get(f"{API}/work-orders/{w['id']}/summary", headers=hdr()).json()
    assert s["agreed_total"] == "1500.00" and s["pending_total"] == "6.00"


def test_portal_totals_events_and_hashes_beyond_1000(client, fake):
    w = open_wo(client)
    fill(fake, w["id"], 1100, n_hidden=200, n_pending=1)
    for i in range(1100):
        fake.tables["work_events"].append({
            "id": str(uuid.uuid4()), "owner_id": A, "work_order_id": w["id"], "event_type": "work_progress", "description": f"e{i}",
            "source_type": "original", "source_reference": None, "visibility": "customer", "created_by": A,
            "corrects_event_id": None, "created_at": (T0 + timedelta(seconds=i)).isoformat()})
    v = view(client, link(client, w))
    assert v["agreed_total"] == "1100.00" and len(v["changes"]) == 1101 and len(v["events"]) >= 1100
    assert [e["description"] for e in v["events"] if e["event_type"] == "work_progress"] == [f"e{i}" for i in range(1100)]  # in order, none lost


def test_portal_decision_hash_uses_the_full_total(client, fake):
    w = open_wo(client)
    fill(fake, w["id"], 1100)
    ag = submit(client, "agreements", mk(client, w, "agreements"))
    tok = link(client, w)
    assert decide(client, tok, "agreement", view(client, tok)["agreements"][0]).status_code == 200
    assert fake.tables["approvals"][0]["snapshot"]["agreed_total"] == "1100.00" and view(client, tok)["agreed_total"] == "2100.00"


def test_over_the_cap_fails_closed_with_503_never_a_partial_total(client, fake, monkeypatch):
    w = open_wo(client)
    fill(fake, w["id"], 1500)
    tok = link(client, w)
    monkeypatch.setattr("app.services.supabase.MAX_ALL", 1200)
    err(client.get(f"{API}/work-orders/{w['id']}/summary", headers=hdr()), 503, "too_many_rows")
    err(client.get(f"{API}/portal", headers=ptok(tok)), 503, "too_many_rows")
    assert not fake.tables["approvals"]
    monkeypatch.setattr("app.services.supabase.MAX_ALL", 10_000)
    assert client.get(f"{API}/work-orders/{w['id']}/summary", headers=hdr()).json()["agreed_total"] == "1500.00"


def test_queries_filter_status_in_the_query_and_order_deterministically(client, fake):
    w = open_wo(client)
    tok = link(client, w)
    n = len(fake.log)
    view(client, tok)
    for m, table, params, *_ in fake.log[n:]:
        if table in ("work_agreements", "permissions", "change_requests") and "agreement_id" not in params:  # not the linked-permissions query
            assert params["status"].startswith("in.(") and "draft" not in params["status"] and params["order"].endswith("id.asc")
        if table in ("attachments", "work_events"):
            assert params["order"].endswith("id.asc") and params["limit"] == "1000"
