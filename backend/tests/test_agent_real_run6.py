"""The gaps of the full real-model run: each with variations the run did not see."""
from datetime import datetime

import pytest

from app.agents import hebrew as H
from app.services.agent import direct
from tests.agent_helpers import API, Script, Talk, call, live_on
from tests.conftest import hdr
from tests.test_agent import app, customer, job, script  # noqa: F401


def _app(app):
    return live_on(app, Script())


NOW = H.to_local(datetime.fromisoformat("2027-01-01T08:00:00+00:00"))


@pytest.mark.parametrize("said, month, day", [("לשלושים בדצמבר", 12, 30), ("לעשרים במרץ", 3, 20), ("לארבעים", None, None)])
def test_a_day_in_words_with_a_prefix_is_a_date(said, month, day):
    got = H.find_date(H.tokens(said), NOW)[0]
    assert (got and (got.month, got.day)) == (month and (month, day))


@pytest.mark.parametrize("said", ["אלף שקל פלוס מעמ", "מאתיים ועוד המעמ", "חמש מאות כולל מעמ"])
def test_vat_typed_without_the_mark(said):
    assert H.vat(H.tokens(said)) in ("add", "included", None) and (said.endswith("המעמ") or H.vat(H.tokens(said)))


@pytest.mark.parametrize("said", ["לאפס חמש שתיים שתיים שתיים שלוש שלוש שלוש שלוש", "לאפס חמש ארבע אחת אחת אחת אחת אחת אחת"])
def test_a_spoken_number_keeps_its_zero_after_a_prefix(said):
    assert H.phone_from_speech(H.tokens(said)).startswith("05")


@pytest.mark.parametrize("said, want", [
    ("עכשיו נדב גל, 052-1234567, הזית אחת", {"customer_name": "נדב גל", "address": "הזית אחת"}),
    ("נדב גל, 052-1234567, האלון 7, להחליף ברז", {"customer_name": "נדב גל", "address": "האלון 7", "title": "להחליף ברז"}),
    ("טוב נדב גל, 052-1234567, צביעת סלון", {"customer_name": "נדב גל", "title": "צביעת סלון"})])
def test_a_new_person_said_in_one_line(said, want):
    got = direct.new_person(said)
    assert {k: got.get(k) for k in want} == want and (("title" in got) == ("title" in want))


@pytest.mark.parametrize("said", ["תמחק את הלקוח הזה", "אפשר למחוק את הלקוחה?"])
def test_deleting_a_customer_is_answered_truthfully(app, said):
    _app(app)
    r = Talk(app).send(said)
    assert "אי אפשר למחוק" in r["say"] and not script(app).seen


def test_an_unknown_name_offers_a_new_customer(app):
    _app(app)
    customer(app)
    r = Talk(app).send("תעדכן לנדב גל טלפון 052-3334445")
    assert "לא מצאתי את נדב גל" in r["say"] and not script(app).seen


@pytest.mark.parametrize("said", ["...", "אהה", "אממ..."])
def test_silence_gets_one_example(app, said):
    _app(app)
    assert "למשל" in Talk(app).send(said)["say"] and not script(app).seen


def test_an_approximate_sum_is_asked_for(app):
    _app(app)
    job(app, customer(app))
    assert "מדויק" in Talk(app).send("תכין הצעה של משהו כמו אלף")["say"]


def test_a_part_the_model_missed_is_asked_about_once_and_never_mixed(app, fake):
    _app(app)
    first, second = job(app, customer(app)), job(app, customer(app, "משה לוי", "0521111111"))
    script(app).add([call("propose_record_note", work_order_id=first["id"], text="להביא סולם")],
                    [call("propose_record_note", work_order_id=second["id"], text="להביא סולם")])
    r = Talk(app).send("אחד, לדנה כהן, המפתח בעציץ. שתיים, למשה לוי, להביא סולם")
    assert len(r["items"]) == 2 and len(script(app).seen) == 2 and "עוד לא רשמתי" not in r["say"], r["say"]
    saved = str(fake.tables)
    assert "המפתח בעציץ" in saved and "להביא סולם" in saved, r["cards"]


def test_a_new_estimate_leaves_only_one_waiting(app, fake):
    _app(app)
    wo = job(app, customer(app))
    ids = []
    for amount in ("2400", "2100"):
        r = app.post(f"{API}/work-orders/{wo['id']}/agreements", json={"add_vat": False, "is_estimate": True, "terms": "הערכה", "items": [{"kind": "labor", "description": "צביעה", "amount": amount}]}, headers=hdr())
        row = r.json()
        assert r.status_code == 201, row
        s = app.post(f"{API}/agreements/{row['id']}/submit", json={"version": row["version"]}, headers=hdr())
        assert s.status_code == 200, s.json()
        ids.append(row["id"])
    assert [a["status"] for a in fake.tables["work_agreements"]] == ["superseded", "pending"], ids
