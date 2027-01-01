"""Flow focus: the customer's feedback after a job, and home's "חדש מהלקוחות" (customer-authored events since the watermark)."""
from datetime import datetime, timedelta, timezone

from tests.conftest import A, B, hdr
from tests.helpers import API, decide, link, mk, open_wo, post, ptok, submit, view
from tests.test_auth import err

FB = f"{API}/portal/feedback"


def finished(client):
    w = open_wo(client)
    t = link(client, w)
    assert post(client, f"/work-orders/{w['id']}/complete").status_code == 200
    return w, t


def news(client, who=A):
    r = client.get(f"{API}/customer-news", headers=hdr(who))
    assert r.status_code == 200, r.text
    return r.json()["items"]


def test_feedback_stored_once_as_customer_event_and_shown(client, fake):
    w, t = finished(client)
    assert view(client, t)["can_feedback"] is True and view(client, t)["feedback"] is None
    r = client.post(FB, json={"text": "  שירות מצוין <b>תודה</b>\nמאוד מרוצה  "}, headers=ptok(t))
    assert r.status_code == 201 and r.json() == {"recorded": True}
    ev = [e for e in fake.tables["work_events"] if e["source_reference"] == "feedback"]
    assert len(ev) == 1 and ev[0]["created_by"] is None and ev[0]["event_type"] == "customer_communication" and ev[0]["work_order_id"] == w["id"]
    assert ev[0]["description"] == "משוב הלקוח: שירות מצוין <b>תודה</b>\nמאוד מרוצה"  # trimmed; HTML stays text (the pages only ever use textContent)
    v = view(client, t)
    assert v["can_feedback"] is False and v["feedback"]["text"] == "שירות מצוין <b>תודה</b>\nמאוד מרוצה"
    err(client.post(FB, json={"text": "עוד פעם"}, headers=ptok(t)), 409, "already_sent")
    assert "feedback_sent" in [a["action"] for a in fake.tables["audit_log"]]


def test_feedback_before_completion_and_bad_input(client, fake):
    w = open_wo(client)
    t = link(client, w)
    err(client.post(FB, json={"text": "מוקדם"}, headers=ptok(t)), 409, "not_completed")
    assert view(client, t)["can_feedback"] is False
    w, t = finished(client)
    for body in ({"text": ""}, {"text": "   "}, {"text": "x" * 1001}, {"text": "a\x00b"}, {}, {"text": "ok", "extra": 1}):
        assert client.post(FB, json=body, headers=ptok(t)).status_code == 422, body
    assert client.post(FB, json={"text": "x" * 1000}, headers=ptok(t)).status_code == 201  # the boundary
    assert not [e for e in fake.tables["work_events"] if e["source_reference"] == "feedback" and e["description"] == "משוב הלקוח: "]


def test_feedback_needs_a_valid_link(client, fake):
    w, t = finished(client)
    err(client.post(FB, json={"text": "x"}), 404, "not_found")
    err(client.post(FB, json={"text": "x"}, headers=ptok("A" * 43)), 404, "not_found")
    _link(fake)["expires_at"] = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()  # an expired link
    err(client.post(FB, json={"text": "x"}, headers=ptok(t)), 404, "not_found")
    assert not [e for e in fake.tables["work_events"] if e["source_reference"] == "feedback"]


def test_feedback_is_per_job_and_per_token(client, fake):
    w1, t1 = finished(client)
    w2, t2 = finished(client)
    assert client.post(FB, json={"text": "ראשון"}, headers=ptok(t1)).status_code == 201
    assert client.post(FB, json={"text": "שני"}, headers=ptok(t2)).status_code == 201
    assert {e["work_order_id"] for e in fake.tables["work_events"] if e["source_reference"] == "feedback"} == {w1["id"], w2["id"]}


def test_news_lists_customer_decisions_then_seen_hides_them(client, fake):
    w = open_wo(client)
    a = submit(client, "agreements", mk(client, w, "agreements"))
    t = link(client, w)
    assert news(client) == []  # nothing from the customer yet (the professional's own events are not news)
    assert decide(client, t, "agreement", view(client, t)["agreements"][0]).status_code == 200
    items = news(client)
    assert len(items) == 1 and "אישר" in items[0]["text"] and items[0]["needs_action"] is False and items[0]["kind"] == "answer"
    assert items[0]["customer_id"] == w["customer_id"] and items[0]["work_order_id"] == w["id"] and items[0]["customer_name"]
    assert news(client, B) == []  # another professional sees nothing
    r = client.post(f"{API}/customer-news/seen", json={"up_to": items[0]["created_at"]}, headers=hdr())
    assert r.status_code == 200 and news(client) == []
    # a later answer is news again; marking seen never goes backwards and never into the future
    r = client.post(f"{API}/customer-news/seen", json={"up_to": "2001-01-01T00:00:00Z"}, headers=hdr())
    assert r.json()["seen_at"] == fake.by_id("profiles", A)["news_seen_at"] and datetime.fromisoformat(r.json()["seen_at"]) > datetime(2020, 1, 1, tzinfo=timezone.utc)
    r = client.post(f"{API}/customer-news/seen", json={"up_to": "2999-01-01T00:00:00Z"}, headers=hdr())
    assert datetime.fromisoformat(r.json()["seen_at"]) <= datetime.now(timezone.utc)


def test_news_declined_needs_action_and_feedback_kind(client, fake):
    w = open_wo(client)
    submit(client, "agreements", mk(client, w, "agreements"))
    t = link(client, w)
    assert decide(client, t, "agreement", view(client, t)["agreements"][0], "rejected").status_code == 200
    items = news(client)
    assert items[0]["needs_action"] is True and "דחה" in items[0]["text"]
    w2, t2 = finished(client)
    client.post(FB, json={"text": "מצוין"}, headers=ptok(t2))
    fb = [i for i in news(client) if i["kind"] == "feedback"]
    assert len(fb) == 1 and "מצוין" in fb[0]["text"]


def test_news_requires_login_and_validates_input(client):
    err(client.get(f"{API}/customer-news"), 401, "unauthorized")
    for body in ({}, {"up_to": "garbage"}, {"up_to": "2026-01-01T00:00:00"}, {"up_to": "2026-01-01T00:00:00Z", "x": 1}):
        assert client.post(f"{API}/customer-news/seen", json=body, headers=hdr()).status_code == 422, body


def _link(fake):  # the first job link: an app invite (docs/CUSTOMER_SYNC.md) may be the row before it
    return next(t for t in fake.tables["portal_tokens"] if t["kind"] == "link")
