"""Round 4c: the customer's history (GET /customers/{id}/history) and the voice intents of ai/lookup that lead to it."""
import uuid
from datetime import datetime, timezone

import pytest

from app.services import ai_voice
from tests.conftest import A, B, hdr
from tests.customer_flow import history_story
from tests.helpers import API, decide, link, mk, post, submit, view
from tests.test_api import mk_customer, mk_wo
from tests.test_auth import err


@pytest.fixture(autouse=True)
def one_part_routes(monkeypatch):
    """These tests answer one part at a time; the guard that forbids it while more waits has its own tests (test_one_answer)."""
    monkeypatch.setattr("app.services.portal._alone", lambda *a: None)

NOW = datetime(2026, 12, 2, 8, 0, tzinfo=timezone.utc)  # Wednesday 10:00 in Israel


@pytest.fixture
def fixed(monkeypatch):
    monkeypatch.setattr(ai_voice, "now", lambda: NOW)


def hist(client, c, who=A, expect=200, **params):
    r = client.get(f"{API}/customers/{c['id']}/history", params=params, headers=hdr(who))
    assert r.status_code == expect, r.text
    return r.json()


def job(client, fake, c, when=None, total=None, who=A, **fields):
    """A job filed under `when` (its completed date). With `total`, an approved agreement of that amount (a legacy one: no items)."""
    w = mk_wo(client, c["id"], who)
    row = fake.by_id("work_orders", w["id"])
    row.update({"status": "completed", "completed_at": when, **fields} if when else fields)
    if total:
        fake.tables["work_agreements"].append({"id": str(uuid.uuid4()), "owner_id": who, "work_order_id": w["id"], "status": "approved", "total_amount": total,
                                               "terms": "ישן", "items": None, "version": 1, "created_at": "2026-01-01T00:00:00+00:00"})
    return w


def ids(body):
    return [i["work_order_id"] for i in body["items"]]


def test_order_newest_first_and_shape(client, fake):
    c = mk_customer(client)
    old, new, mid = (job(client, fake, c, d, "100.00") for d in ("2025-01-01T10:00:00+00:00", "2026-06-01T10:00:00+00:00", "2025-09-01T10:00:00+00:00"))
    body = hist(client, c)
    assert ids(body) == [new["id"], mid["id"], old["id"]]
    assert body["customer"] == {"full_name": "דנה כהן", "phone": "050-123-4567", "email": None, "address": "רחוב הרצל 1, תל אביב"}
    assert set(body["items"][0]) == {"work_order_id", "title", "status", "opened_at", "completed_at", "agreed_total", "visit_fee", "summary_text", "changes_count"}
    assert body["totals"] == {"jobs": 3, "agreed_total_sum": "300.00", "visit_fees_sum": "0.00"} and body["limit"] == 20 and body["offset"] == 0


def test_filing_date_is_completed_else_opened_else_created(client, fake):
    c = mk_customer(client)
    only_created = mk_wo(client, c["id"])  # a draft: created now
    opened = job(client, fake, c, opened_at="2020-05-05T10:00:00+00:00")
    done = job(client, fake, c, "2019-05-05T10:00:00+00:00", opened_at="2025-05-05T10:00:00+00:00")
    assert ids(hist(client, c)) == [only_created["id"], opened["id"], done["id"]]
    assert ids(hist(client, c, **{"from": "2020-01-01T00:00:00Z", "to": "2021-01-01T00:00:00Z"})) == [opened["id"]]  # opened, not created
    assert ids(hist(client, c, **{"from": "2019-01-01T00:00:00Z", "to": "2020-01-01T00:00:00Z"})) == [done["id"]]  # completed wins over opened


def test_period_boundaries_from_inclusive_to_exclusive(client, fake):
    c = mk_customer(client)
    at_from = job(client, fake, c, "2026-03-01T00:00:00+00:00")
    inside = job(client, fake, c, "2026-04-01T00:00:00+00:00")
    at_to = job(client, fake, c, "2026-05-01T00:00:00+00:00")
    just_before = job(client, fake, c, "2026-02-28T23:59:59+00:00")
    body = hist(client, c, **{"from": "2026-03-01T00:00:00Z", "to": "2026-05-01T00:00:00Z"})
    assert ids(body) == [inside["id"], at_from["id"]] and body["totals"]["jobs"] == 2
    assert at_to["id"] not in ids(body) and just_before["id"] not in ids(body)
    assert ids(hist(client, c, **{"from": "2026-05-01T00:00:00Z"}))[0] == at_to["id"]  # open-ended


def test_israel_midnight_and_offsets(client, fake):
    c = mk_customer(client)
    winter_in = job(client, fake, c, "2026-02-28T22:00:00+00:00")  # 01.03 00:00 in Israel (UTC+2)
    winter_out = job(client, fake, c, "2026-02-28T21:59:59+00:00")
    summer_in = job(client, fake, c, "2026-05-31T21:00:00+00:00")  # 01.06 00:00 in Israel (UTC+3)
    summer_out = job(client, fake, c, "2026-05-31T20:59:59+00:00")
    got = ids(hist(client, c, **{"from": "2026-03-01T00:00:00+02:00", "to": "2026-06-01T00:00:00+03:00"}))
    assert winter_in["id"] in got and summer_out["id"] in got and winter_out["id"] not in got and summer_in["id"] not in got
    assert ids(hist(client, c, **{"from": "2026-02-28T22:00:00Z", "to": "2026-05-31T21:00:00Z"})) == got  # the same instants, written in UTC


def test_dst_change_day_is_one_period(client, fake):
    c = mk_customer(client)  # 2026-03-27: the clocks move forward at 02:00, so that local day has 23 hours
    before = job(client, fake, c, "2026-03-26T21:59:59+00:00")
    inside = [job(client, fake, c, t) for t in ("2026-03-26T22:00:00+00:00", "2026-03-27T10:00:00+00:00", "2026-03-27T20:59:59+00:00")]
    after = job(client, fake, c, "2026-03-27T21:00:00+00:00")
    got = ids(hist(client, c, **{"from": "2026-03-27T00:00:00+02:00", "to": "2026-03-28T00:00:00+03:00"}))
    assert sorted(got) == sorted(w["id"] for w in inside) and before["id"] not in got and after["id"] not in got


def test_paging_totals_cover_the_whole_period(client, fake):
    c = mk_customer(client)
    ws = [job(client, fake, c, f"2026-0{i}-10T10:00:00+00:00", "10.00") for i in range(1, 6)]
    p1, p2, p3 = (hist(client, c, limit=2, offset=o) for o in (0, 2, 4))
    assert ids(p1) + ids(p2) + ids(p3) == [w["id"] for w in reversed(ws)] and len(p3["items"]) == 1
    assert p1["totals"] == p2["totals"] == p3["totals"] == {"jobs": 5, "agreed_total_sum": "50.00", "visit_fees_sum": "0.00"}
    assert hist(client, c, offset=9)["items"] == [] and hist(client, c, limit=50)["limit"] == 50
    for bad in ({"limit": 0}, {"limit": 51}, {"offset": -1}, {"limit": "x"}):
        assert client.get(f"{API}/customers/{c['id']}/history", params=bad, headers=hdr()).status_code == 422, bad


def test_empty_history(client):
    c = mk_customer(client)
    body = hist(client, c)
    assert body["items"] == [] and body["totals"] == {"jobs": 0, "agreed_total_sum": "0.00", "visit_fees_sum": "0.00"}


def test_isolation_and_auth(client, fake):
    c = mk_customer(client)
    job(client, fake, c, "2026-01-01T00:00:00+00:00", "999.00")
    r = client.get(f"{API}/customers/{c['id']}/history", headers=hdr(B))
    err(r, 404, "not_found")
    assert "999" not in r.text and not [a for a in fake.tables["audit_log"] if a["action"] == "customer_history_viewed"]  # nothing viewed, nothing logged
    err(client.get(f"{API}/customers/{uuid.uuid4()}/history", headers=hdr()), 404, "not_found")
    assert client.get(f"{API}/customers/{c['id']}/history").status_code == 401
    assert hist(client, mk_customer(client, B), B)["items"] == []  # B's own customer holds none of A's jobs


@pytest.mark.parametrize("params", [{"from": "2026-01-01T00:00:00", "to": "2026-02-01T00:00:00Z"}, {"from": "2026-01-01"}, {"to": "garbage"},
                                    {"from": "2026-02-01T00:00:00Z", "to": "2026-01-01T00:00:00Z"}, {"from": "2026-01-01T00:00:00Z", "to": "2026-01-01T00:00:00Z"},
                                    {"from": "2000-01-01T00:00:00Z", "to": "2011-01-01T00:00:00Z"}])
def test_bad_dates_are_422(client, params):
    c = mk_customer(client)
    assert client.get(f"{API}/customers/{c['id']}/history", params=params, headers=hdr()).status_code == 422


def test_ten_years_is_allowed(client):
    c = mk_customer(client)
    assert hist(client, c, **{"from": "2000-01-01T00:00:00Z", "to": "2009-12-30T00:00:00Z"})["totals"]["jobs"] == 0  # 3650 days


def test_totals_equal_the_engine_visit_fee_separate_rejected_not_counted(client, fake):
    c = mk_customer(client)
    w = mk_wo(client, c["id"])
    client.patch(f"{API}/work-orders/{w['id']}", json={"status": "open"}, headers=hdr())
    submit(client, "agreements", mk(client, w, "agreements", total_amount="500.00"))
    tok = link(client, w)
    assert decide(client, tok, "agreement", view(client, tok)["agreements"][0]).status_code == 200
    ch = submit(client, "changes", mk(client, w, "changes", additional_amount="70.00"))
    rej = submit(client, "changes", mk(client, w, "changes", additional_amount="9000.00", description="לא מאושר"))
    submit(client, "changes", mk(client, w, "changes", additional_amount="5000.00", description="ממתין"))  # pending: not agreed yet
    for row, decision in ((ch, "approved"), (rej, "rejected")):
        item = next(x for x in view(client, tok)["changes"] if x["id"] == row["id"])  # fresh each time: the view hash moves with every decision
        assert decide(client, tok, "change_request", item, decision).status_code == 200
    fake.tables["appointments"].append({"id": str(uuid.uuid4()), "owner_id": A, "work_order_id": w["id"], "kind": "diagnosis", "status": "confirmed",
                                        "fee_total": "118.00", "add_vat": True, "starts_at": "2026-01-01T10:00:00+00:00", "created_at": "2026-01-01T00:00:00+00:00"})
    fake.tables["work_events"].append({"id": str(uuid.uuid4()), "owner_id": A, "work_order_id": w["id"], "event_type": "completion_summary",
                                       "description": "החלפתי ברז <b>x</b>\nשורה שנייה " + "ש" * 300, "created_at": "2026-01-02T00:00:00+00:00"})
    bill = client.get(f"{API}/work-orders/{w['id']}/bill", headers=hdr()).json()
    card = client.get(f"{API}/customers/{c['id']}/summary", headers=hdr()).json()["current_work"]
    body = hist(client, c)
    it = body["items"][0]
    assert it["agreed_total"] == bill["total"] == card["agreed_total"] == "570.00"  # 500 + 70: not the rejected 9000, not the pending 5000
    assert it["visit_fee"] == "118.00" == bill["visit_fee"]["amount"] and it["changes_count"] == 1
    assert it["summary_text"] == "החלפתי ברז <b>x</b>"  # the first line, as plain text
    assert body["totals"] == {"jobs": 1, "agreed_total_sum": "570.00", "visit_fees_sum": "118.00"}  # the fee is not in the agreed total
    fake.tables["work_events"][-1]["description"] = "ש" * 300
    assert len(hist(client, c)["items"][0]["summary_text"]) == 200


def test_legacy_agreement_without_items(client, fake):
    c = mk_customer(client)
    job(client, fake, c, "2025-01-01T00:00:00+00:00", "1234.50")
    job(client, fake, c, "2025-02-01T00:00:00+00:00")  # no agreement at all
    assert hist(client, c)["totals"] == {"jobs": 2, "agreed_total_sum": "1234.50", "visit_fees_sum": "0.00"}


def test_hebrew_and_html_come_back_as_data(client):
    c = mk_customer(client, full_name="<script>alert(1)</script> דנה")
    mk_wo(client, c["id"], title='<img src=x onerror=1> "ציפוי"')
    body = hist(client, c)
    assert body["customer"]["full_name"] == "<script>alert(1)</script> דנה" and body["items"][0]["title"] == '<img src=x onerror=1> "ציפוי"'


def test_audit_row_has_ids_and_dates_only(client, fake):
    c = mk_customer(client)
    job(client, fake, c, "2026-01-05T00:00:00+00:00", "4321.00")
    hist(client, c, **{"from": "2026-01-01T00:00:00Z", "to": "2026-02-01T00:00:00Z"})
    hist(client, c)
    rows = [a for a in fake.tables["audit_log"] if a["action"] == "customer_history_viewed"]
    assert len(rows) == 2 and rows[0]["owner_id"] == A and rows[0]["actor"] == "professional" and rows[0]["work_order_id"] is None
    assert rows[0]["details"] == {"customer_id": c["id"], "from": "2026-01-01T00:00:00+00:00", "to": "2026-02-01T00:00:00+00:00"}
    assert rows[1]["details"] == {"customer_id": c["id"], "from": None, "to": None}
    assert "4321" not in str(rows) and "050-123" not in str(rows)


def test_queries_do_not_grow_with_the_jobs(client, fake):
    c = mk_customer(client)

    def count():
        fake.log.clear()
        hist(client, c)
        return len([1 for m, t, *_ in fake.log if t != "auth/v1/.well-known/jwks.json"])

    for i in range(2):
        job(client, fake, c, f"2026-01-0{i + 1}T00:00:00+00:00", "10.00")
    few = count()
    for i in range(7):
        job(client, fake, c, f"2026-02-0{i + 1}T00:00:00+00:00", "10.00")
    assert count() == few <= 14


def test_shared_history_story_offline(client):
    def check(r, status, step):
        assert r.status_code == status, f"{step}: expected {status}, got {r.status_code}"
        return r.json() if r.content else None

    history_story(client, hdr(), hdr(B), check, uuid.uuid4().hex[:8])


# ---- voice intents ----
def lookup(client, text):
    return post(client, "/ai/lookup", {"text": text}).json()


@pytest.fixture
def dana(client):
    return mk_customer(client, A, full_name="דנה כהן", phone="050-123-4567")


@pytest.mark.parametrize("text,intent,period", [
    ("מה המצב אצל דנה?", "status", None),
    ("מה המצב אצל דנה השנה", "status", None),  # a period means nothing for a status check
    ("תראה לי את ההיסטוריה של דנה", "history", None),
    ("כל העבודות של דנה", "history", None),
    ("מה עשיתי אצל דנה", "history", None),
    ("היסטוריה של דנה בשנה שעברה", "history", ("2024-12-31T22:00:00Z", "2025-12-31T22:00:00Z")),
    ("כמה גביתי מדנה השנה", "period_sum", ("2025-12-31T22:00:00Z", "2026-12-31T22:00:00Z")),
    ("כמה גביתי מדנה בשנה שעברה", "period_sum", ("2024-12-31T22:00:00Z", "2025-12-31T22:00:00Z")),
    ("כמה שילמה דנה בחודש שעבר?", "period_sum", ("2026-10-31T22:00:00Z", "2026-11-30T22:00:00Z")),
    ("כמה שילם אצל דנה החודש", "period_sum", ("2026-11-30T22:00:00Z", "2026-12-31T22:00:00Z")),
    ("מה הסכום של דנה השבוע", "period_sum", ("2026-11-28T22:00:00Z", "2026-12-05T22:00:00Z")),
    ("כמה גביתי מדנה מ-1.3 עד 31.5", "period_sum", ("2026-02-28T22:00:00Z", "2026-05-31T21:00:00Z")),  # DST starts on 27.3: the end is UTC+3
    ("כמה גביתי מדנה מ-1.3.2025 עד 31.3.2025", "period_sum", ("2025-02-28T22:00:00Z", "2025-03-31T21:00:00Z")),
    ("כמה גביתי מדנה בשלושת החודשים האחרונים", "period_sum", ("2026-09-01T21:00:00Z", "2026-12-02T22:00:00Z")),
    ("כמה גביתי מדנה בשנת 2024", "period_sum", ("2023-12-31T22:00:00Z", "2024-12-31T22:00:00Z")),
    ("מה עשיתי בפעם הקודמת אצל דנה", "last_job", None),
    ("העבודה האחרונה של דנה", "last_job", None),
    ("מה עשיתי אצל דנה בפעם הקודמת?", "last_job", None),  # the demo sentence: "what I did at X" + "last time" is the last job, not the history
])
def test_intents_and_periods(client, fixed, dana, text, intent, period):
    t = lookup(client, text)
    assert t["status"] == "completed", t
    d = t["result"]["data"]
    assert d["intent"] == intent and [c["id"] for c in d["candidates"]] == [dana["id"]], text
    assert (d.get("period") and (d["period"]["from"], d["period"]["to"])) == period, text
    pre = post(client, f"/ai/tasks/{t['id']}/confirm").json()["prefill"]
    assert pre == {"customer_id": dana["id"], "view": {"status": "summary", "last_job": "last_job"}.get(intent, "history"),
                   **({"from": period[0], "to": period[1]} if period else {})}


@pytest.mark.parametrize("text,ask", [
    ("כמה גביתי מדנה", "לאיזו תקופה"),  # a sum needs a period
    ("כמה גביתי מדנה מ-1.3 עד 31.2", "התאריכים"),  # no such date
    ("כמה גביתי מדנה מ-1.5 עד 1.3", "הטווח"),  # backwards
    ("כמה גביתי מדנה מ-1.1.2000 עד 1.1.2015", "הטווח"),  # over ten years
    ("כמה גביתי מדנה באפס החודשים האחרונים", "כמה זמן"),
    ("תראה לי את ההיסטוריה וכמה גביתי מדנה השנה", "מה לראות"),  # two intents
    ("מה עשיתי בפעם הקודמת, היסטוריה של דנה", "מה לראות"),
    ("כמה גביתי השנה", "אצל איזה לקוח"),  # no customer
])
def test_unclear_intent_or_period_is_one_question(client, fixed, dana, text, ask):
    t = lookup(client, text)
    assert t["status"] == "needs_clarification" and ask in t["result"]["question"] and t["result"]["data"] is None, (text, t)


def test_candidates_rules_are_unchanged(client, fixed, dana):
    mk_customer(client, A, full_name="דנה לוי", phone="050-000-0000")
    mk_customer(client, B, full_name="דנה ברק")
    two = lookup(client, "כמה גביתי מדנה השנה")
    d = two["result"]["data"]
    assert len(d["candidates"]) == 2 and d["question"] == "מי מהן?" and d["intent"] == "period_sum"  # never chosen alone
    err(post(client, f"/ai/tasks/{two['id']}/confirm"), 422, "choose_customer")
    pick = post(client, f"/ai/tasks/{two['id']}/confirm", {"customer_id": dana["id"]}).json()["prefill"]
    assert pick["customer_id"] == dana["id"] and pick["view"] == "history" and set(pick) == {"customer_id", "view", "from", "to"}
    assert lookup(client, "כמה גביתי מנועה השנה")["status"] == "needs_clarification"  # nobody stored by that name
    by_phone = lookup(client, "היסטוריה של 050-000-0000")["result"]["data"]
    assert [c["full_name"] for c in by_phone["candidates"]] == ["דנה לוי"] and by_phone["intent"] == "history"


def test_old_lookup_results_still_confirm(client, fake, fixed, dana):
    t = lookup(client, "מה המצב אצל דנה?")
    next(r for r in fake.tables["ai_tasks"] if r["id"] == t["id"])["result"]["data"].pop("intent")  # a task stored before this round
    assert post(client, f"/ai/tasks/{t['id']}/confirm").json()["prefill"] == {"customer_id": dana["id"], "view": "summary"}


# ---- security review fixes ----
@pytest.mark.parametrize("params", [{"from": "0001-01-01T00:00:00+02:00", "to": "9999-12-31T23:59:59-05:00"}, {"from": "9999-12-31T23:59:59-05:00"},
                                    {"to": "0001-01-01T00:00:00+02:00"}, {"from": "0001-01-01T00:00:00Z", "to": "0001-01-02T00:00:00+14:00"},
                                    {"from": "9999-12-31T00:00:00-12:00", "to": "9999-12-31T23:59:59-12:00"}])
def test_extreme_dates_are_422_not_500(client, params):
    c = mk_customer(client)
    assert client.get(f"{API}/customers/{c['id']}/history", params=params, headers=hdr()).status_code == 422


@pytest.mark.parametrize("text", ["כמה גביתי מדנה מ-1.3.9999 עד 1.4.9999", "כמה גביתי מדנה מ-1.3.0001 עד 1.4.0001", "כמה גביתי מדנה מ-1.3.1999 עד 1.4.1999",
                                  "כמה גביתי מדנה מ-1.3.2100 עד 1.4.2100", "כמה גביתי מדנה מ-1.3 עד ١.٤",  # Arabic-Indic digits are not dates
                                  "כמה גביתי מדנה בש٣ החודשים האחרונים", "כמה גביתי מדנה ב٣ החודשים האחרונים"])
def test_odd_periods_are_one_question(client, fixed, dana, text):
    t = lookup(client, text)
    assert t["status"] == "needs_clarification" and t["result"]["data"] is None, (text, t)


def test_prefill_takes_only_from_and_to_of_the_period(client, fake, fixed, dana):
    t = lookup(client, "כמה גביתי מדנה השנה")
    other = mk_customer(client, B, full_name="אחר")
    row = next(r for r in fake.tables["ai_tasks"] if r["id"] == t["id"])
    row["result"]["data"]["period"] = {**row["result"]["data"]["period"], "customer_id": other["id"], "view": "x"}
    pre = post(client, f"/ai/tasks/{t['id']}/confirm").json()["prefill"]
    assert set(pre) == {"customer_id", "view", "from", "to"} and pre["customer_id"] == dana["id"] and pre["view"] == "history"


def test_too_many_jobs_is_422_range_too_large(client, fake):
    c = mk_customer(client)

    def add(n):
        fake.tables["work_orders"].extend({"id": str(uuid.uuid4()), "owner_id": A, "customer_id": c["id"], "title": "x", "status": "draft", "opened_at": None,
                                           "completed_at": None, "created_at": "2026-01-01T00:00:00+00:00", "updated_at": "2026-01-01T00:00:00+00:00"} for _ in range(n))

    add(2000)
    assert hist(client, c)["totals"]["jobs"] == 2000  # exactly at the cap is fine
    add(1)
    err(client.get(f"{API}/customers/{c['id']}/history", headers=hdr()), 422, "range_too_large")
