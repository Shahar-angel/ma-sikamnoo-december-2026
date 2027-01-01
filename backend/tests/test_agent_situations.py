"""General behaviour behind the real-life situations list: what the server itself guarantees. Scripted model."""
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from app.services.agent import brain
from app.services.agent.spoken import Said
from tests.agent_helpers import Talk, call, text
from tests.conftest import hdr
from tests.test_agent import app, customer, job, script  # noqa: F401 (app is a fixture)
from tests.test_agent_actions import propose, visit

IL = ZoneInfo("Asia/Jerusalem")


@pytest.mark.parametrize("said, hidden", [
    ("מספר האשראי שלו 4580 1234 5678 9012 תרשום", "4580"),
    ("הסיסמה של המערכת היא כלב123", "כלב"),
    ("תעודת זהות שלו אפס שתיים שלוש ארבע חמש שש שבע", "שלוש"),
    ("ת.ז. 023456789", "023456789"),
])
def test_secrets_never_reach_the_model_or_the_answer(app, said, hidden):
    script(app).add([text("בסדר")])
    r = Talk(app).send(said)
    assert hidden not in str(script(app).seen[-1][1]) and "לא שומרים" in r["say"]


def test_paying_by_card_is_not_a_secret():
    assert brain.scrub("הוא שילם באשראי מחר בעשר") == "הוא שילם באשראי מחר בעשר"
    assert brain.scrub("הטלפון 050-1234567") == "הטלפון 050-1234567"


def test_a_clash_and_a_night_hour_are_shown_and_said(app):
    one, two = customer(app), customer(app, "אבי פרץ", "050-3333333")
    at, _ = visit(app, job(app, one), 3, 23)
    w = job(app, two)
    r = propose(app, Talk(app), "schedule_visit", f"תקבע לאבי פרץ ב-{at.day}.{at.month} בשעה 23:00", work_order_id=w["id"], date=at.date().isoformat(), time="23:00")
    warned = [x["value"] for x in r["cards"][0]["lines"] if x["label"] == "שימו לב"]
    assert any("דנה כהן" in w for w in warned) and any("מחוץ לשעות" in w for w in warned) and "שימו לב" in r["say"], r


@pytest.mark.parametrize("said, minutes", [("תדחה לדנה כהן את הביקור ביום", 1440), ("תקדים לדנה כהן את הביקור בשעה", -60),
                                           ("תדחה לדנה כהן את הביקור בשבוע", 10080)])
def test_moving_relative_to_the_visit_shows_old_and_new(app, said, minutes):
    w = job(app, customer(app))
    at, _ = visit(app, w, 10, 12)
    r = propose(app, Talk(app), "move_visit", said, work_order_id=w["id"], delay_minutes=minutes)
    lines = {x["label"]: x["value"] for x in r["cards"][0]["lines"]}
    new = at + timedelta(minutes=minutes)
    assert f"{new:%d.%m.%Y}" in lines["מועד חדש"] and f"{at:%d.%m.%Y}" in lines["המועד עד עכשיו"], lines


def test_earlier_is_not_taken_when_not_said():
    assert Said(["תדחה בשעה"], datetime.now(timezone.utc)).number(-60) is None


def test_a_job_is_found_by_what_it_is_about_and_an_empty_search_gives_the_newest(app):
    c = customer(app)
    job(app, c, "החלפת דוד")
    for query in ("הדוד", ""):
        script(app).add([call("find_customer", query=query)], [text("דנה כהן")])
        Talk(app).send("מה עם ההוא עם הדוד")
        assert "דנה כהן" in str(script(app).seen[-1][1][-1]), (query, script(app).seen[-1][1][-1])


@pytest.mark.parametrize("words", ["נראה לי שכן", "אולי", "כן, אבל בעשר", "מצוין, עוד פעם טעית", "לא שלא לבטל", "כן כן הבנתי"])
def test_hesitation_and_complaints_approve_nothing(words):
    assert not brain.YES.match(words)


def test_yes_before_any_card_approves_nothing(app):
    script(app).add([text("מה לעשות?")])
    r = Talk(app).send("כן כן")
    assert not r["done"]
