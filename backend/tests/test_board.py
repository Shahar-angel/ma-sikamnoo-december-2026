"""The customers board: one status line and one next step per customer, from services/nextstep (docs/TESTER_ROUND_2.md §3)."""
from datetime import datetime, timedelta, timezone

import pytest

from app.services import nextstep
from tests.conftest import A, B, hdr
from tests.helpers import API, open_wo, post

NOW = datetime(2026, 12, 20, 8, tzinfo=timezone.utc)
JOB = {"id": "j", "status": "open", "created_at": "2026-12-10T08:00:00+00:00"}


def ap(status="confirmed", kind="work", days=1, **more):
    return {"id": "a", "kind": kind, "status": status, "starts_at": (NOW + timedelta(days=days)).isoformat(), "created_at": "2026-12-18T08:00:00+00:00", **more}


def ag(status, created="2026-12-18T08:00:00+00:00"):
    return {"id": "g", "status": status, "created_at": created}


def st(job=JOB, appts=(), ags=(), changes=(), perms=(), diag=True):
    return nextstep.customer_status("c", job, list(appts), list(ags), list(changes), list(perms), diag, NOW)


@pytest.mark.parametrize("got,group,action,line", [
    (st(job=None), "done", "new_job", "אין עבודה פתוחה"),
    (st(job={**JOB, "status": "completed", "completed_at": "2026-12-19T08:00:00+00:00"}), "done", "new_job", "הסתיימה אתמול"),
    (st(), "mine", "visit", "אין מועד לאבחון"),
    (st(diag=False), "mine", "estimate", "אין עדיין הצעת מחיר"),
    (st(ags=[ag("pending")]), "customer", "resend", "ההצעה נשלחה לפני יומיים, אין תשובה"),
    (st(appts=[ap("proposed", "diagnosis")]), "customer", "resend", "המועד נשלח לפני יומיים"),
    (st(appts=[ap("proposed", days=-1)]), "mine", "visit", "המועד עבר"),
    (st(ags=[ag("rejected")]), "mine", "fix", "לא אישר/ה לפני יומיים"),
    (st(appts=[ap("declined")]), "mine", "fix", "לא אישר/ה"),
    (st(appts=[ap("declined"), {**ap("proposed"), "id": "b", "created_at": "2026-12-19T08:00:00+00:00"}]), "customer", "resend", "המועד נשלח אתמול"),
    (st(appts=[ap("confirmed", "diagnosis")]), "work", "estimate", "אבחון מחר ב-10:00, הצעה אחריו"),
    (st(appts=[ap("confirmed", "diagnosis", -1)]), "mine", "estimate", "האבחון הסתיים"),
    (st(appts=[ap()], ags=[ag("approved")]), "work", "start", "ביקור מחר ב-10:00"),
    (st(ags=[ag("approved")]), "mine", "visit", "ההצעה אושרה, אין מועד"),
    (st(appts=[ap(days=-1)], ags=[ag("approved")]), "mine", "start", "הביקור היה אתמול"),
    (st(job={**JOB, "status": "in_progress"}, ags=[ag("approved")]), "work", "finish", "העבודה בביצוע"),
    (st(job={**JOB, "status": "in_progress"}, changes=[{"id": "h", "status": "pending", "created_at": "2026-12-20T07:00:00+00:00"}]), "customer", "resend", "התוספת נשלחה היום"),
    (st(ags=[ag("draft")]), "mine", "estimate", "ועוד לא נשלחה"),
])
def test_every_state_has_a_group_a_line_and_one_next_step(got, group, action, line):
    assert (got["group"], got["action"]["key"]) == (group, action), got
    assert line in got["line"]
    assert got["action"]["label"] == nextstep.ACTIONS[action] and got["ids"]["customer_id"] == "c"


def test_the_board_route_orders_by_urgency_and_shows_only_my_customers(client):
    http, h = client, hdr(A)
    w = open_wo(client, title="נזילה")
    post(client, "/customers", {"full_name": "בלי עבודה", "phone": "050-2222222", "address": "הגפן 6"}, A)
    name = http.get(f"{API}/customers/{w['customer_id']}", headers=h).json()["full_name"]
    body = http.get(f"{API}/customers/board", headers=h).json()
    assert [g["key"] for g in body["groups"]] == ["mine", "customer", "work", "done"]
    assert [(i["full_name"], i["group"], i["title"]) for i in body["items"]] == [(name, "mine", "נזילה"), ("בלי עבודה", "done", None)]
    assert body["items"][0]["ids"]["work_order_id"] and "rank" not in body["items"][0]
    assert [i["titles"] for i in body["items"]] == [["נזילה"], []]  # the search finds by job titles; only my own (B sees nothing below)
    assert http.get(f"{API}/customers/board", headers=hdr(B)).json()["items"] == []
    assert http.get(f"{API}/customers/board").status_code == 401


def test_each_slot_says_where_the_estimate_stands(client):
    w = open_wo(client)
    at = (datetime.now(timezone.utc) + timedelta(days=2)).replace(second=0, microsecond=0)
    post(client, f"/work-orders/{w['id']}/appointments", {"kind": "diagnosis", "starts_at": at.isoformat()}, A)
    span = {"from": datetime.now(timezone.utc).isoformat()}
    state = lambda: client.get(f"{API}/appointments", params=span, headers=hdr(A)).json()["items"][0]["estimate"]
    assert state() == "after_diagnosis"
    ag = post(client, f"/work-orders/{w['id']}/agreements", {"total_amount": "100.00", "terms": "הצעה"}, A).json()
    assert state() == "after_diagnosis"  # a draft was not sent
    post(client, f"/agreements/{ag['id']}/submit", {"version": ag["version"]}, A)
    assert state() == "pending"


def fact(**kw):
    return (st(**kw)["fact"] or {}).get("key")


def test_what_was_forgotten_is_one_fact_and_only_when_true():
    old = "2026-12-10T08:00:00+00:00"
    assert fact(ags=[ag("pending")]) == "no_answer" and st(ags=[ag("pending", old)])["fact"]["line"] == "ההצעה מחכה לתשובה כבר 10 ימים"
    assert fact(ags=[ag("pending", "2026-12-19T08:00:00+00:00")]) is None  # one day is not forgotten yet
    assert fact(appts=[ap("confirmed", "diagnosis", -1)]) == "no_estimate"
    assert fact(ags=[ag("approved")]) == "no_work_time"
    assert fact(ags=[ag("approved")], appts=[ap()]) is None  # a time is set
    done = ap("confirmed", "work", -3)
    assert fact(ags=[ag("approved", old)], appts=[done]) == "visit_passed"  # nothing recorded after it
    later = [{"created_at": "2026-12-18T09:00:00+00:00"}]
    assert st(ags=[ag("approved", old)], appts=[done])["fact"]["days"] == 3
    assert nextstep.customer_status("c", JOB, [done], [ag("approved", old)], [], [], True, NOW, later)["fact"] is None  # a note was written
