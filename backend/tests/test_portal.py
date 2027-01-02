import json
import logging
import re
import secrets
from datetime import datetime, timedelta, timezone

import pytest

from tests.conftest import A, B, SECRET_VALUE, hdr, settings
from tests.fake_supabase import PUB
from tests.helpers import API, PNG, decide, link, mk, open_wo, post, ptok, raw_attachment, sha, submit, view
from tests.test_auth import err
from tests.test_records import EV, up

@pytest.fixture(autouse=True)
def one_part_routes(monkeypatch):
    """The per-part rules (version, hash, trigger, audit) live under the one-part routes; their whole-request guard has its own test (test_one_answer)."""
    monkeypatch.setattr("app.services.portal._alone", lambda req: None)


TOP = {"work_order", "customer", "has_email", "expires_at", "agreed_total", "appointments", "professional", "request", "agreements", "permissions", "changes", "events", "attachments", "overrun", "updates", "bill", "feedback", "can_feedback"}
MONEY = {"items", "net_amount", "add_vat", "subtotal", "vat_rate", "vat_amount"}
ITEM = {"id", "status", "awaiting_decision", "version", "view_hash"}


def scenario(client):
    w = open_wo(client)
    a = submit(client, "agreements", mk(client, w, "agreements"))
    p = submit(client, "permissions", mk(client, w, "permissions"))
    c = submit(client, "changes", mk(client, w, "changes"))
    return w, a, p, c, link(client, w)


# ---- links ----
def test_link_created_once_only_hash_stored_url_format(client, fake):
    w = open_wo(client)
    r = post(client, f"/work-orders/{w['id']}/portal-link")
    assert r.status_code == 201
    url = r.json()["url"]
    m = re.fullmatch(r"https://portal\.example\.test/portal\.html#([A-Za-z0-9_-]{43})", url)
    assert m
    token = m.group(1)
    (row,) = [t for t in fake.tables["portal_tokens"] if t["kind"] == "link"]
    assert row["token_hash"] == sha(token) and row["owner_id"] == A and row["work_order_id"] == w["id"]
    assert token not in json.dumps(fake.tables, default=str) and token not in json.dumps(fake.log, default=str)
    days = (datetime.fromisoformat(row["expires_at"]) - datetime.now(timezone.utc)).days
    assert days in (29, 30)
    assert r.headers["cache-control"] == "no-store" and r.headers["referrer-policy"] == "no-referrer"
    assert [a["action"] for a in fake.tables["audit_log"]] == ["app_invite_created", "portal_link_created"]  # the first message also invites to the app
    assert token not in json.dumps(fake.tables["audit_log"])


def test_the_visit_note_never_reaches_the_customer(client, fake):
    w = open_wo(client)
    when = (datetime.now(timezone.utc) + timedelta(days=3)).replace(second=0, microsecond=0).isoformat()
    assert post(client, f"/work-orders/{w['id']}/appointments", {"kind": "work", "starts_at": when, "note": "קוד לשער 4321"}).status_code == 201
    t = link(client, w)
    for r in (client.get(f"{API}/portal", headers=ptok(t)), client.get(f"{API}/work-orders/{w['id']}/request", headers=hdr())):
        assert r.status_code == 200 and "4321" not in r.text


def test_old_links_stay_until_revoked_and_a_new_phone_revokes_them(client, fake):
    w = open_wo(client)
    t1 = link(client, w)
    t2 = link(client, w)
    assert t1 != t2
    assert [client.get(f"{API}/portal", headers=ptok(t)).status_code for t in (t1, t2)] == [200, 200]  # the old message opens the page as it is now
    assert client.patch(f"{API}/customers/{w['customer_id']}", json={"address": "הגפן 9"}, headers=hdr()).status_code == 200
    assert client.get(f"{API}/portal", headers=ptok(t1)).status_code == 200  # only a new phone revokes
    assert client.patch(f"{API}/customers/{w['customer_id']}", json={"phone": "052-9998887"}, headers=hdr()).status_code == 200
    assert [client.get(f"{API}/portal", headers=ptok(t)).status_code for t in (t1, t2)] == [404, 404]
    t3 = link(client, w)
    r = client.delete(f"{API}/work-orders/{w['id']}/portal-link", headers=hdr())
    assert r.status_code == 200 and r.json() == {"revoked": 1}
    assert client.get(f"{API}/portal", headers=ptok(t3)).status_code == 404
    assert "portal_link_revoked" in [a["action"] for a in fake.tables["audit_log"]]


def test_link_draft_cross_owner_and_unconfigured(client, fake, make_client):
    from tests.test_api import mk_customer, mk_wo
    draft = mk_wo(client, mk_customer(client)["id"])
    err(post(client, f"/work-orders/{draft['id']}/portal-link"), 409, "work_order_draft")
    w = open_wo(client)
    n = len(fake.log)
    err(post(client, f"/work-orders/{w['id']}/portal-link", who=B), 404, "not_found")
    err(client.delete(f"{API}/work-orders/{w['id']}/portal-link", headers=hdr(B)), 404, "not_found")
    assert not [e for e in fake.log[n:] if e[1] == "portal_tokens"]  # ownership failed before any service-role call
    no_base = make_client(portal_base_url="")
    err(post(no_base, f"/work-orders/{w['id']}/portal-link"), 503, "service_unavailable")


def test_missing_secret_key_is_503_never_a_fallback(fake):
    from fastapi.testclient import TestClient
    from app.main import create_app
    from app.core.config import Settings
    from tests.fake_supabase import URL
    s = Settings(supabase_url=URL, publishable_key=PUB, secret_key="", portal_base_url="https://p.example.test")
    c = TestClient(create_app(s, fake.transport()), raise_server_exceptions=False)
    with c:
        w = open_wo(c)
        err(post(c, f"/work-orders/{w['id']}/portal-link"), 503, "service_unavailable")
        err(c.get(f"{API}/portal", headers=ptok(secrets.token_urlsafe(32))), 503, "service_unavailable")
        n = len(fake.log)
        err(c.get(f"{API}/portal", headers=ptok(secrets.token_urlsafe(32))), 503, "service_unavailable")
        assert not [e for e in fake.log[n:] if e[1] in ("portal_tokens", "work_orders")]
        assert not any(e[4].get("apikey") == "" for e in fake.log)
        assert not fake.tables["portal_tokens"]


# ---- token handling: one identical 404 ----
def test_all_bad_tokens_get_the_identical_404(client, fake):
    w = open_wo(client)
    good = link(client, w)
    w2 = open_wo(client)
    expired = link(client, w2)
    fake.tables["portal_tokens"][-1]["expires_at"] = (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat()
    w3 = open_wo(client)
    revoked = link(client, w3)
    client.delete(f"{API}/work-orders/{w3['id']}/portal-link", headers=hdr())
    bodies = set()
    for h in ({}, ptok(""), ptok("short"), ptok("a" * 43 + "!"), ptok(secrets.token_urlsafe(32)), ptok(expired), ptok(revoked), ptok(good[:-1] + ("A" if good[-1] != "A" else "B")),
              {"X-Portal-Token": "x" * 5000}):
        r = client.get(f"{API}/portal", headers=h)
        assert r.status_code == 404, (h, r.text)
        bodies.add(r.text)
    assert len(bodies) == 1
    for r in (client.post(f"{API}/portal/decisions", headers=ptok(expired), json={"type": "change_request", "id": w["id"], "version": 1, "decision": "approved", "view_hash": "0" * 64}),
              client.get(f"{API}/portal/attachments/{w['id']}/url", headers=ptok(revoked))):
        assert r.status_code == 404 and r.text in bodies


def test_token_only_from_header_never_query_or_cookie(client):
    w = open_wo(client)
    t = link(client, w)
    assert client.get(f"{API}/portal", params={"token": t}).status_code == 404
    assert client.get(f"{API}/portal", params={"X-Portal-Token": t}).status_code == 404
    assert client.get(f"{API}/portal", headers={"Cookie": f"X-Portal-Token={t}"}).status_code == 404
    assert client.get(f"{API}/portal", headers={"Authorization": f"Bearer {t}"}).status_code == 404
    assert client.get(f"{API}/portal", headers=ptok(t)).status_code == 200


def test_rate_limit_per_ip_before_database(make_client, fake):
    c = make_client(portal_rate_limit_per_minute=3)
    n = len(fake.log)
    codes = [c.get(f"{API}/portal", headers=ptok(secrets.token_urlsafe(32))).status_code for _ in range(5)]
    assert codes == [404, 404, 404, 429, 429]
    assert len([e for e in fake.log[n:] if e[1] == "portal_tokens"]) == 3  # the limited calls never reached the database


def test_rate_limit_per_token_hash(make_client, fake):
    c = make_client(portal_rate_limit_per_minute=3, trust_proxy=True)
    tok = secrets.token_urlsafe(32)
    codes = [c.get(f"{API}/portal", headers={**ptok(tok), "X-Forwarded-For": f"1.1.1.{i}"}).status_code for i in range(5)]
    assert codes == [404, 404, 404, 429, 429]  # different IPs, same token
    n = len(fake.log)
    assert c.get(f"{API}/portal", headers={**ptok(tok), "X-Forwarded-For": "1.1.1.99"}).status_code == 429
    assert len(fake.log) == n


# ---- portal view ----
def test_portal_view_is_an_allowlist(client, fake):
    w, a, p, c, tok = scenario(client)
    ev = post(client, f"/work-orders/{w['id']}/events", EV).json()
    internal = post(client, f"/work-orders/{w['id']}/events", {**EV, "event_type": "system", "visibility": "internal", "description": "פנימי"}).json()
    att = up(client, w, event_id=ev["id"]).json()
    up(client, w, event_id=internal["id"])
    raw_attachment(fake, w)
    r = client.get(f"{API}/portal", headers=ptok(tok))
    v = r.json()
    assert set(v) == TOP
    assert set(v["work_order"]) == {"title", "address", "in_progress"} and set(v["customer"]) == {"full_name", "address"}  # G-28: no phone
    for kind in ("agreements", "permissions", "changes"):
        assert len(v[kind]) == 1 and ITEM <= set(v[kind][0]) and v[kind][0]["awaiting_decision"] is True
    assert set(v["agreements"][0]) == ITEM | MONEY | {"terms", "total_amount", "currency", "is_estimate", "has_unknown", "overrun_cap", "revised"}
    assert set(v["permissions"][0]) == ITEM | {"permitted_scope", "maximum_amount", "conditions", "valid_until"}
    assert set(v["changes"][0]) == ITEM | MONEY | {"description", "additional_amount", "additional_time"}
    assert all(set(e) == {"event_type", "description", "created_at", "author"} for e in v["events"])
    assert [e["description"] for e in v["events"] if e["event_type"] != "system"] == [EV["description"]]
    assert "פנימי" not in r.text and all(e["author"] == "professional" for e in v["events"])
    assert [f["id"] for f in v["attachments"]] == [att["id"]] and set(v["attachments"][0]) == {"id", "file_name", "file_type", "created_at"}
    for leak in (A, att["storage_path"], "owner_id", "storage_path", "token", "audit", "created_by", "work_order_id", "customer_id", "snapshot"):
        assert leak not in r.text, leak
    assert r.headers["cache-control"] == "no-store" and r.headers["referrer-policy"] == "no-referrer"


def test_portal_hides_drafts_cancelled_and_other_work_orders(client, fake):
    w = open_wo(client)
    mk(client, w, "agreements")  # draft
    mk(client, w, "permissions")
    c = mk(client, w, "changes")
    fake.tables["change_requests"][0]["status"] = "cancelled"
    other = open_wo(client)
    submit(client, "changes", mk(client, other, "changes", description="של עבודה אחרת"))
    v = view(client, link(client, w))
    assert v["agreements"] == [] and v["permissions"] == [] and v["changes"] == [] and "אחרת" not in json.dumps(v, ensure_ascii=False)
    assert c["id"] not in json.dumps(v)


def test_event_author_system_when_created_by_null(client, fake):
    w, a, p, c, tok = scenario(client)
    post(client, f"/work-orders/{w['id']}/events", EV)
    v = view(client, tok)
    approve = decide(client, tok, "change_request", v["changes"][0])
    assert approve.status_code == 200
    evs = view(client, tok)["events"]
    assert [e["author"] for e in evs if e["event_type"] == "approval"] == ["system"]
    assert [e["author"] for e in evs if e["event_type"] == "new_finding"] == ["professional"]


def test_hebrew_and_html_pass_through_as_data(client):
    w = open_wo(client)
    submit(client, "agreements", mk(client, w, "agreements", terms="<img src=x onerror=alert(1)> שלום"))
    v = view(client, link(client, w))
    assert v["agreements"][0]["terms"] == "<img src=x onerror=alert(1)> שלום"


# ---- decisions ----
def test_decisions_full_flow_totals_and_audit(client, fake):
    w, a, p, c, tok = scenario(client)
    v = view(client, tok)
    assert v["agreed_total"] == "0.00"
    r = decide(client, tok, "agreement", v["agreements"][0])
    assert r.status_code == 200 and r.json() == {"type": "agreement", "id": a["id"], "decision": "approved", "recorded": True}
    assert r.headers["cache-control"] == "no-store"
    token_row = next(t for t in fake.tables["portal_tokens"] if t["kind"] == "link")
    ap = fake.tables["approvals"][0]
    assert ap["customer_identity_reference"] == token_row["id"] and ap["request_version"] == 1 and ap["owner_id"] == A
    assert ap["snapshot"]["customer"]["full_name"] and ap["snapshot"]["work_order"]["title"]
    v = view(client, tok)
    assert v["agreed_total"] == "1000.00" and v["agreements"][0]["status"] == "approved" and v["agreements"][0]["awaiting_decision"] is False
    assert "view_hash" not in v["agreements"][0]
    v = view(client, tok)  # the agreed total changed, so the other items were re-rendered with new hashes
    assert decide(client, tok, "change_request", v["changes"][0]).status_code == 200
    v = view(client, tok)
    assert decide(client, tok, "permission", v["permissions"][0], "rejected").status_code == 200
    v = view(client, tok)
    assert v["agreed_total"] == "1100.00" and v["permissions"][0]["status"] == "rejected"
    s = client.get(f"{API}/work-orders/{w['id']}/summary", headers=hdr()).json()
    assert s["agreed_total"] == v["agreed_total"] and s["pending_total"] == "0.00"  # one shared function
    acts = [x for x in fake.tables["audit_log"] if x["action"] == "decision"]
    assert len(acts) == 3 and all(x["actor"] == "customer" for x in acts)
    dump = json.dumps(fake.tables["audit_log"], default=str)
    for secret in (tok, sha(tok), "050-123-4567", "דנה כהן", "הרצל"):
        assert secret not in dump
    assert all(e[4]["apikey"] == SECRET_VALUE and "authorization" not in e[4] for e in fake.log if e[1] in ("portal_tokens", "approvals", "audit_log"))


def test_double_decision_is_409_and_one_approval(client, fake):
    w, a, p, c, tok = scenario(client)
    item = view(client, tok)["changes"][0]
    assert decide(client, tok, "change_request", item).status_code == 200
    err(decide(client, tok, "change_request", item), 409, "already_decided")
    err(decide(client, tok, "change_request", item, "rejected"), 409, "already_decided")
    assert len(fake.tables["approvals"]) == 1


def test_race_double_click_caught_by_database_trigger(client, fake):
    w, a, p, c, tok = scenario(client)
    item = view(client, tok)["changes"][0]
    # the second click passes the pre-check while the first one already decided: the trigger is the authority
    import app.services.portal as portal

    real_load = portal._load
    state = {"n": 0}

    async def load_then_decide(sv, t):
        v = await real_load(sv, t)
        state["n"] += 1
        if state["n"] == 1:  # between our read and our insert, another click decides it
            fake.tables["change_requests"][0]["status"] = "approved"
        return v
    portal._load = load_then_decide
    try:
        err(decide(client, tok, "change_request", item), 409, "conflict")
    finally:
        portal._load = real_load
    assert not fake.tables["approvals"]


def test_stale_version_and_changed_view_rejected_before_insert(client, fake):
    w, a, p, c, tok = scenario(client)
    v = view(client, tok)
    item = v["changes"][0]
    # the professional edits and resubmits: version 2
    client.patch(f"{API}/changes/{c['id']}", json={"additional_amount": "999.00"}, headers=hdr())
    err(decide(client, tok, "change_request", item), 404, "not_found")  # back to draft: no longer shown
    submit(client, "changes", {"id": c["id"], "version": 2})
    err(decide(client, tok, "change_request", item), 409, "stale_version")
    new = view(client, tok)["changes"][0]
    assert new["version"] == 2 and new["additional_amount"] == "999.00"
    # a hash from the old view with the right version is also refused
    err(decide(client, tok, "change_request", new, view_hash=item["view_hash"]), 409, "view_changed")
    assert not fake.tables["approvals"]


@pytest.mark.parametrize("edit", [("work-orders", "title", "כותרת חדשה"), ("work-orders", "description", "תיאור אחר"), ("work-orders", "address", "רחוב אחר 2"),
                                  ("customers", "full_name", "שם אחר"), ("customers", "phone", "03-999-9999"), ("customers", "address", "כתובת אחרת")])
def test_view_changed_between_get_and_decision(client, fake, edit):
    w, a, p, c, tok = scenario(client)
    item = view(client, tok)["agreements"][0]
    table, field, value = edit
    rid = w["id"] if table == "work-orders" else w["customer_id"]
    assert client.patch(f"{API}/{table}/{rid}", json={field: value}, headers=hdr()).status_code == 200
    if field == "phone":  # the old number's links stop altogether
        err(decide(client, tok, "agreement", item), 404, "not_found")
        return
    err(decide(client, tok, "agreement", item), 409, "view_changed")
    assert not fake.tables["approvals"]
    assert decide(client, tok, "agreement", view(client, tok)["agreements"][0]).status_code == 200  # a fresh view works


def test_agreed_total_change_alters_other_hashes(client, fake):
    w, a, p, c, tok = scenario(client)
    v = view(client, tok)
    assert decide(client, tok, "agreement", v["agreements"][0]).status_code == 200
    err(decide(client, tok, "change_request", v["changes"][0]), 409, "view_changed")  # the agreed total it showed was 0.00


def test_decision_ids_cross_work_order_and_cross_owner(client, fake):
    w, a, p, c, tok = scenario(client)
    other, oa, op, oc, otok = scenario(client)
    body = lambda item, kind: {"type": kind, "id": item["id"], "version": 1, "decision": "approved", "view_hash": "0" * 64}
    ov = view(client, otok)
    err(client.post(f"{API}/portal/decisions", json=body(ov["changes"][0], "change_request"), headers=ptok(tok)), 404, "not_found")
    wb = open_wo(client, B)
    cb = submit(client, "changes", mk(client, wb, "changes", who=B), B)
    err(client.post(f"{API}/portal/decisions", json=body(cb, "change_request"), headers=ptok(tok)), 404, "not_found")
    err(client.post(f"{API}/portal/decisions", json=body(cb, "agreement"), headers=ptok(tok)), 404, "not_found")  # wrong type for the id
    assert not fake.tables["approvals"]


@pytest.mark.parametrize("over", [{"view_hash": "xyz"}, {"view_hash": "A" * 64}, {"decision": "maybe"}, {"type": "work_order"}, {"version": 0},
                                  {"id": "nope"}, {"owner_id": A}, {"extra": 1}])
def test_decision_body_validation(client, over):
    w, a, p, c, tok = scenario(client)
    item = view(client, tok)["changes"][0]
    body = {"type": "change_request", "id": item["id"], "version": 1, "decision": "approved", "view_hash": item["view_hash"], **over}
    r = client.post(f"{API}/portal/decisions", json=body, headers=ptok(tok))
    assert r.status_code == 422 and r.json()["error"]["code"] == "validation_error"


def test_audit_failure_for_decision_still_returns_result_and_logs(client, fake, caplog):
    w, a, p, c, tok = scenario(client)
    item = view(client, tok)["changes"][0]
    fake.fail, fake.fail_table = (500, "XX000"), "audit_log"
    caplog.set_level(logging.DEBUG)
    r = decide(client, tok, "change_request", item)
    assert r.status_code == 200 and r.json()["recorded"] is True
    assert fake.tables["approvals"] and "decision" not in [x["action"] for x in fake.tables["audit_log"]]
    assert "audit write failed: decision" in caplog.text and "decision recorded without audit entry" in caplog.text
    assert tok not in caplog.text and sha(tok) not in caplog.text and "secret-detail" not in caplog.text


def test_customer_cannot_approve_when_work_order_edits_pending_agreement_withdrawn(client, fake):
    w, a, p, c, tok = scenario(client)
    item = view(client, tok)["agreements"][0]
    post(client, f"/agreements/{a['id']}/withdraw")
    err(decide(client, tok, "agreement", item), 404, "not_found")  # superseded items are hidden


# ---- attachments via portal ----
def test_portal_attachment_url(client, fake):
    w = open_wo(client)
    ev = post(client, f"/work-orders/{w['id']}/events", EV).json()
    sysev = post(client, f"/work-orders/{w['id']}/events", {**EV, "event_type": "system", "visibility": "internal"}).json()
    good, hidden, loose = up(client, w, event_id=ev["id"]).json(), up(client, w, event_id=sysev["id"]).json(), raw_attachment(fake, w)
    tok = link(client, w)
    r = client.get(f"{API}/portal/attachments/{good['id']}/url", headers=ptok(tok))
    assert r.status_code == 200 and 60 <= r.json()["expires_in"] <= 300 and r.json()["url"].startswith("https://proj.supabase.test/storage/")
    assert fake.signed[-1][2] == "service"
    assert r.headers["cache-control"] == "no-store" and r.headers["referrer-policy"] == "no-referrer"
    assert set(r.json()) == {"url", "expires_in"}
    other = open_wo(client)
    oev = post(client, f"/work-orders/{other['id']}/events", EV).json()
    foreign = up(client, other, event_id=oev["id"]).json()
    bodies = {client.get(f"{API}/portal/attachments/{x}/url", headers=ptok(tok)).text for x in (hidden["id"], loose["id"], foreign["id"], w["id"])}
    assert len(bodies) == 1 and '"not_found"' in bodies.pop()
    assert client.get(f"{API}/portal/attachments/nope/url", headers=ptok(tok)).status_code == 422


def test_every_service_query_is_scoped_to_token_work_order_and_owner(client, fake):
    w, a, p, c, tok = scenario(client)
    other = open_wo(client)
    submit(client, "changes", mk(client, other, "changes"))
    n = len(fake.log)
    view(client, tok)
    for method, table, params, body, h in fake.log[n:]:
        if table == "portal_tokens":
            continue
        if table == "profiles":  # the professional's own name and phone for the customer: by the token's owner id
            assert params == {"id": f"eq.{A}"} and h["apikey"] == SECRET_VALUE
            continue
        assert method == "GET" and h["apikey"] == SECRET_VALUE
        assert params.get("owner_id") == f"eq.{A}", (table, params)
        assert params.get("work_order_id", params.get("id")) == f"eq.{w['id']}" or table == "customers", (table, params)


def test_secrets_not_in_logs_or_errors(client, fake, caplog):
    caplog.set_level(logging.DEBUG)
    w, a, p, c, tok = scenario(client)
    view(client, tok)
    client.get(f"{API}/portal", headers=ptok(secrets.token_urlsafe(32)))
    fake.fail = 500
    r = client.get(f"{API}/portal", headers=ptok(tok))
    assert r.status_code == 502 and "internal" not in r.text and "secret-detail" not in r.text
    for s in (tok, sha(tok), SECRET_VALUE, PUB, "secret-detail"):
        assert s not in caplog.text, s


def test_live_links_per_job_are_bounded_and_finishing_the_job_ends_them_all(client, fake):
    w = open_wo(client)
    tokens = [link(client, w) for _ in range(7)]
    live = [t for t in fake.tables["portal_tokens"] if t["revoked_at"] is None and t["kind"] == "link"]
    assert len(live) == 5 and client.get(f"{API}/portal", headers=ptok(tokens[-1])).status_code == 200
    assert [client.get(f"{API}/portal", headers=ptok(t)).status_code for t in tokens].count(404) == 2
    for row in live:  # as if they had months left
        row["expires_at"] = (datetime.now(timezone.utc) + timedelta(days=90)).isoformat()
    assert client.post(f"{API}/work-orders/{w['id']}/complete", headers=hdr()).status_code == 200
    assert client.patch(f"{API}/work-orders/{w['id']}", json={"status": "closed"}, headers=hdr()).status_code == 200
    assert all(datetime.fromisoformat(t["expires_at"]) <= datetime.now(timezone.utc) + timedelta(days=14) for t in live)
