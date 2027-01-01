"""Round 3: complete, completion summary, manual-copy notifications, attachment list and file events, cancel change."""
import json
import logging
import uuid

import pytest

from tests.conftest import A, B, hdr
from tests.helpers import API, PNG, decide, link, mk, open_wo, post, ptok, submit, view
from tests.test_auth import err
from tests.test_records import EV, up


def status(client, w):
    return client.get(f"{API}/work-orders/{w['id']}", headers=hdr()).json()["status"]


def complete(client, w, who=A):
    return post(client, f"/work-orders/{w['id']}/complete", None, who)


def to(client, w, s):
    assert client.patch(f"{API}/work-orders/{w['id']}", json={"status": s}, headers=hdr()).status_code == 200


# ---- complete ----
@pytest.mark.parametrize("start", ["open", "in_progress", "awaiting_action"])
def test_complete_from_allowed_states_audited(client, fake, start):
    w = open_wo(client)
    to(client, w, start) if start != "open" else None
    r = complete(client, w)
    assert r.status_code == 200 and r.json()["status"] == "completed"
    assert status(client, w) == "completed"
    assert [a["action"] for a in fake.tables["audit_log"]] == ["work_order_completed"]
    err(complete(client, w), 409, "invalid_transition")  # not twice


def test_complete_refused_while_awaiting_customer_approval_and_for_draft_closed(client, fake):
    from tests.test_api import mk_customer, mk_wo
    draft = mk_wo(client, mk_customer(client)["id"])
    err(complete(client, draft), 409, "invalid_transition")
    w = open_wo(client)
    to(client, w, "awaiting_customer_approval")
    err(complete(client, w), 409, "awaiting_customer_approval")
    assert status(client, w) == "awaiting_customer_approval"
    to(client, w, "in_progress")
    fake.tables["work_orders"][-1]["status"] = "closed"
    err(complete(client, w), 409, "invalid_transition")


@pytest.mark.parametrize("kind", ["agreements", "permissions", "changes"])
def test_complete_refused_with_pending_request(client, kind):
    w = open_wo(client)
    submit(client, kind, mk(client, w, kind))
    err(complete(client, w), 409, "pending_requests")
    assert status(client, w) == "open"


def test_complete_after_pending_is_cancelled_and_cross_owner_and_portal_token(client, fake):
    w = open_wo(client)
    c = submit(client, "changes", mk(client, w, "changes"))
    err(complete(client, w, B), 404, "not_found")
    assert post(client, f"/changes/{c['id']}/cancel").status_code == 200
    tok = link(client, w)
    assert client.post(f"{API}/work-orders/{w['id']}/complete", headers=ptok(tok)).status_code == 401  # the customer cannot complete
    assert complete(client, w).status_code == 200


def test_complete_is_conditional_on_status(client, fake):
    w = open_wo(client)
    fake.before_patch = lambda table, params: fake.tables["work_orders"][0].update(status="awaiting_customer_approval")
    err(complete(client, w), 409, "status_changed")
    assert status(client, w) == "awaiting_customer_approval"


def test_patch_cannot_set_completed(client):
    w = open_wo(client)
    err(client.patch(f"{API}/work-orders/{w['id']}", json={"status": "completed"}, headers=hdr()), 409, "invalid_transition")


# ---- completion summary ----
def summary(client, w, body, who=A):
    return post(client, f"/work-orders/{w['id']}/completion-summary", body, who)


def test_summary_only_for_completed_adds_customer_visible_event(client, fake):
    w = open_wo(client)
    err(summary(client, w, {"text": "סיכום"}), 409, "not_completed")
    complete(client, w)
    r = summary(client, w, {"text": "העבודה הושלמה <b>בהצלחה</b>"})
    assert r.status_code == 201 and r.json()["event_type"] == "completion_summary" and r.json()["source_type"] == "professional_confirmed"
    ev = fake.tables["work_events"][-1]
    assert ev["visibility"] == "customer" and ev["created_by"] == A
    assert [e for e in view(client, link(client, w))["events"] if e["event_type"] == "completion_summary"][0]["description"] == "העבודה הושלמה <b>בהצלחה</b>"
    assert not fake.tables["notifications"] and [t["kind"] for t in fake.tables["portal_tokens"]].count("link") == 1  # nothing was sent
    err(summary(client, w, {"text": "x"}, B), 404, "not_found")
    for bad in ({"text": ""}, {"text": "   "}, {}, {"text": "x", "owner_id": A}, {"text": "x" * 5001}):
        err(summary(client, w, bad), 422, "validation_error")


def task(fake, wo, task_type="completion_summary", status="completed", owner=A):
    row = {"id": str(uuid.uuid4()), "owner_id": owner, "work_order_id": wo["id"], "task_type": task_type, "input_reference": None,
           "result": {}, "confidence": 0.9, "status": status, "created_at": "2026-01-01T00:00:00+00:00"}
    fake.tables["ai_tasks"].append(row)
    return row


def test_summary_marks_own_ai_task_confirmed_only(client, fake):
    w = open_wo(client)
    other = open_wo(client)
    complete(client, w)
    good = task(fake, w)
    r = summary(client, w, {"text": "סיכום", "ai_task_id": good["id"]})
    assert r.status_code == 201 and good["status"] == "confirmed"
    n = len(fake.tables["work_events"])
    for bad in (task(fake, w, "analyze"), task(fake, w, status="dismissed"), task(fake, other), task(fake, w, owner=B), {"id": str(uuid.uuid4())}):
        err(summary(client, w, {"text": "סיכום", "ai_task_id": bad["id"]}), 422, "invalid_reference")
    assert len(fake.tables["work_events"]) == n  # nothing was recorded for a refused reference


# ---- notifications ----
def notify(client, w, kind="portal_link", who=A):
    return post(client, f"/work-orders/{w['id']}/notifications", {"type": kind}, who)


def test_notification_manual_copy_never_stores_token(client, fake, caplog):
    caplog.set_level(logging.DEBUG)
    w = open_wo(client)
    r = notify(client, w)
    assert r.status_code == 201, r.text
    b = r.json()
    assert b["status"] == "manual_copy" and b["destination"] == "050-123-4567" and "דנה כהן" in b["message"] and "wa.me" not in json.dumps(b)
    assert b["url"].startswith("https://portal.example.test/portal.html#") and b["copy_text"] == f"{b['message']}\n{b['url']}"
    token = b["url"].split("#")[1]
    row = fake.tables["notifications"][0]
    assert row["status"] == "manual_copy" and row["destination"] == "050-123-4567" and row["notification_type"] == "portal_link"
    for where in (fake.tables["notifications"], fake.tables["audit_log"], fake.log[:-1], caplog.text):
        assert token not in json.dumps(where, default=str) and b["url"] not in json.dumps(where, default=str)
    assert view(client, token)["work_order"]["title"]  # the link works
    assert r.headers["cache-control"] == "no-store"


def test_notification_completion_and_refusals(client, fake, make_client):
    from tests.test_api import mk_customer, mk_wo
    draft = mk_wo(client, mk_customer(client)["id"])
    err(notify(client, draft), 409, "work_order_draft")
    w = open_wo(client)
    err(notify(client, w, "completion"), 409, "not_completed")
    complete(client, w)
    r = notify(client, w, "completion")
    assert r.status_code == 201 and "הושלמה" in r.json()["message"] and fake.tables["notifications"][0]["notification_type"] == "completion"
    err(notify(client, w, who=B), 404, "not_found")
    err(post(client, f"/work-orders/{w['id']}/notifications", {"type": "sms"}), 422, "validation_error")
    err(post(client, f"/work-orders/{w['id']}/notifications", {"type": "portal_link", "destination": "x"}), 422, "validation_error")
    n = len(fake.tables["notifications"])
    err(notify(make_client(portal_base_url=""), w), 503, "service_unavailable")
    assert len(fake.tables["notifications"]) == n


# ---- attachments ----
def test_upload_without_event_creates_customer_visible_file_event(client, fake):
    w = open_wo(client)
    att = up(client, w, show_to_customer="true").json()
    ev = next(e for e in fake.tables["work_events"] if e["id"] == att["event_id"])
    assert ev["event_type"] == "file" and ev["visibility"] == "customer" and ev["created_by"] == A and ev["source_type"] == "original"
    v = view(client, link(client, w))
    assert [f["id"] for f in v["attachments"]] == [att["id"]] and any(e["event_type"] == "file" for e in v["events"])
    n = len([e for e in fake.tables["work_events"] if e["event_type"] == "file"])
    given = post(client, f"/work-orders/{w['id']}/events", EV).json()
    up(client, w, event_id=given["id"])
    assert len([e for e in fake.tables["work_events"] if e["event_type"] == "file"]) == n  # an explicit event is used, none added


def test_upload_event_failure_logs_orphan(client, fake, caplog):
    w = open_wo(client)
    fake.fail, fake.fail_table = (500, "XX000"), "work_events"
    err(up(client, w), 500, "attachment_incomplete")
    assert list(fake.objects)[0] in caplog.text and not fake.tables["attachments"]


def test_attachment_list_own_only_paged(client):
    w, other = open_wo(client), open_wo(client)
    ids = [up(client, w).json()["id"] for _ in range(3)]
    up(client, other)
    r = client.get(f"{API}/work-orders/{w['id']}/attachments", headers=hdr())
    assert r.status_code == 200 and sorted(i["id"] for i in r.json()["items"]) == sorted(ids)
    assert set(r.json()["items"][0]) == {"id", "event_id", "file_name", "file_type", "created_at"}
    assert len(client.get(f"{API}/work-orders/{w['id']}/attachments", params={"limit": 2}, headers=hdr()).json()["items"]) == 2
    err(client.get(f"{API}/work-orders/{w['id']}/attachments", headers=hdr(B)), 404, "not_found")
    err(client.get(f"{API}/work-orders/{w['id']}/attachments", params={"limit": 101}, headers=hdr()), 422, "validation_error")


# ---- cancel change ----
@pytest.mark.parametrize("submitted", [False, True])
def test_cancel_draft_or_pending(client, fake, submitted):
    w = open_wo(client)
    c = mk(client, w, "changes")
    c = submit(client, "changes", c) if submitted else c
    r = post(client, f"/changes/{c['id']}/cancel")
    assert r.status_code == 200 and r.json()["status"] == "cancelled"
    assert "change_cancelled" in [a["action"] for a in fake.tables["audit_log"]]
    err(post(client, f"/changes/{c['id']}/cancel"), 409, "invalid_state")
    assert view(client, link(client, w))["changes"] == []  # hidden from the customer
    summary_ = client.get(f"{API}/work-orders/{w['id']}/summary", headers=hdr()).json()
    assert summary_["pending_total"] == "0.00"


def test_cancel_decided_other_owner_and_stale(client, fake):
    w = open_wo(client)
    c = submit(client, "changes", mk(client, w, "changes"))
    err(post(client, f"/changes/{c['id']}/cancel", who=B), 404, "not_found")
    tok = link(client, w)
    assert decide(client, tok, "change_request", view(client, tok)["changes"][0]).status_code == 200
    err(post(client, f"/changes/{c['id']}/cancel"), 409, "invalid_state")
    c2 = mk(client, w, "changes")
    fake.before_patch = lambda table, params: fake.tables["change_requests"][-1].update(version=9)  # edited meanwhile
    err(post(client, f"/changes/{c2['id']}/cancel"), 409, "status_changed")
    assert fake.tables["change_requests"][-1]["status"] == "draft"
