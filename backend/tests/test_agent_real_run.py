"""Root causes of the first real-model run (R1-R8): the exact lines, with the model passing ids wrongly, partly or not at all."""
from datetime import datetime, timedelta, timezone

import pytest

from tests.agent_helpers import Talk, call, text
from tests.test_agent import app, customer, job, script  # noqa: F401 (app is a fixture)
from tests.test_agent_actions import IL, propose, visit


@pytest.fixture
def dana(app):
    c = customer(app)
    return c, job(app, c, "איטום הגג"), job(app, c, "החלפת ברז במטבח")


def job_of(fake):
    return [x for x in fake.tables["ai_tasks"] if x.get("result", {}).get("action")][-1]["result"]["work_order_id"]


def card(r):
    assert r["cards"], r["say"]
    return r["cards"][0]


@pytest.mark.parametrize("ids", [{}, {"work_order_id": "tap"}])
def test_r1_r2_the_screens_customer_and_the_job_words(app, dana, ids):
    c, roof, tap = dana
    t = Talk(app, ids={"customer_id": c["id"]})
    r = propose(app, t, "start_work", "התחלתי")
    assert "איטום הגג" in r["say"] and "החלפת ברז" in r["say"] and "אצל איזה לקוח" not in r["say"], r["say"]
    r = propose(app, t, "start_work", "את הגג", item_id=r["items"][0]["id"], **({"work_order_id": tap["id"]} if ids else {}))
    assert card(r)["ready"] and roof["id"] in card(r)["page"], r


@pytest.mark.parametrize("words", ["תרשום שיש סדק בגג", "תרשום שיש סדק, זה לגג", "תרשום בעבודת הגג שיש סדק"])
@pytest.mark.parametrize("wrong", [False, True])
def test_r2_job_words_beat_a_wrong_id(app, fake, dana, words, wrong):
    c, roof, tap = dana
    t = Talk(app, ids={"customer_id": c["id"]})
    r = propose(app, t, "record_note", words, text="יש סדק", **({"work_order_id": tap["id"]} if wrong else {}))
    assert card(r)["ready"] and job_of(fake) == roof["id"], r


def test_r2_not_that_one(app, fake, dana):
    c, roof, tap = dana
    r = propose(app, Talk(app, ids={"customer_id": c["id"]}), "record_note", "תרשום שצריך סולם. לברז, לא לגג", text="צריך סולם")
    assert card(r)["ready"] and job_of(fake) == tap["id"], r


def test_r2_the_job_finds_the_customer(app, fake):
    m = customer(app, "משה לוי", "050-3333333", address="סוקולוב 22 חולון")
    shutter = job(app, m, "תיקון תריס")
    job(app, customer(app), "איטום הגג")
    for words in ("התחלתי את התריס", "התחלתי אצל זה מסוקולוב"):
        r = propose(app, Talk(app), "start_work", words)
        assert card(r)["ready"] and job_of(fake) == shutter["id"], (words, r)


def test_r3_r6_the_named_visit_and_never_the_excluded_one(app, dana):
    c, roof, _ = dana
    tomorrow, _ = visit(app, roof, 1, 10)
    later, appt = visit(app, roof, 5, 14)
    for words in (["תשלח לה את הביקור השני"], ["תבטל ביקור", "לא, לא את של מחר"]):
        t = Talk(app, ids={"work_order_id": roof["id"]})
        action = "send_visit" if "תשלח" in words[0] else "cancel_visit"
        for w in words:
            r = propose(app, t, action, w, **({"item_id": r["items"][0]["id"]} if w != words[0] else {}))
        assert "למי הכוונה" not in r["say"] and "יש כמה לקוחות" not in r["say"]
        assert f"{later:%H:%M}" in str(card(r)["lines"]) + r["say"] or appt["id"] in str(r), (words, r)


def test_r4_what_was_said_before_the_which_question_is_kept(app, dana):
    c, roof, _ = dana
    tomorrow, appt = visit(app, roof, 1, 10)
    visit(app, roof, 5, 14)
    customer(app, "דנה לוי", "050-2222222")
    t = Talk(app)
    script(app).add([call("propose_cancel_visit")])
    r = t.send("תבטל את הביקור של דנה כהאן מחר")
    r = propose(app, t, "cancel_visit", "כן, כהן")
    assert card(r)["ready"] and f"{tomorrow:%d.%m.%Y}" in str(card(r)["lines"]), r


def test_r4_an_hour_range_is_not_november(app, dana):
    c, roof, _ = dana
    tomorrow, _ = visit(app, roof, 1, 10)
    visit(app, roof, 5, 14)
    t = Talk(app)
    script(app).add([call("propose_move_visit", date=tomorrow.date().isoformat(), time="11:00")])
    r = t.send("תזיז את הביקור של מחר בעשר לאחת עשרה")
    r = propose(app, t, "move_visit", "אצל דנה כהן", item_id=r["items"][0]["id"] if r["items"] else None)
    lines = str(card(r)["lines"])
    assert f"{tomorrow:%d.%m.%Y}" in lines and "11:00" in lines and "11." + str(tomorrow.year) not in lines, r


def test_r4_an_amount_with_no_line_is_one_labour_line(app, dana):
    c, roof, tap = dana
    r = propose(app, Talk(app, ids={"work_order_id": tap["id"]}), "draft_estimate", "הצעת מחיר שבע מאות חמישים")
    assert card(r)["ready"] and "750" in str(card(r)["lines"]), r


def test_r5_a_customer_left_out_is_said(app, dana):
    c, roof, _ = dana
    other = customer(app, "אבי פרץ", "050-6666666")
    job(app, other, "נזילה")
    script(app).add([call("propose_record_note", work_order_id=roof["id"], text="סולם")])
    r = Talk(app).send("אצל דנה כהן תרשום סולם ואצל אבי פרץ תקבע ביקור")
    assert "אבי פרץ" in r["say"], r["say"]


def test_r7_booking_never_moves_and_says_there_is_one(app, dana):
    c, roof, _ = dana
    at, appt = visit(app, roof, 3, 10)
    new = (at + timedelta(days=1)).date()
    r = propose(app, Talk(app, ids={"work_order_id": roof["id"]}), "move_visit", f"תקבע ביקור לדנה כהן ב-{new.day}.{new.month} באחת עשרה",
                appointment_id=appt["id"], date=new.isoformat(), time="11:00")
    got = card(r)
    assert got["action"] == "schedule_visit" and any("כבר יש ביקור" in x["value"] for x in got["lines"]), got


@pytest.mark.parametrize("said, minutes", [("בשלושים דקות", 30), ("בחצי שעה", 30), ("בעשרים דקות", 20), ("שעה", 60)])
def test_r8_any_length_answers_how_late(app, dana, said, minutes):
    c, roof, _ = dana
    at, _ = visit(app, roof, 1, 13)
    t = Talk(app)
    r = propose(app, t, "move_visit", "אני מאחר לדנה כהן מחר")
    r = propose(app, t, "move_visit", said, item_id=r["items"][0]["id"])
    assert f"{at + timedelta(minutes=minutes):%H:%M}" in str(card(r)["lines"]), r


def test_bring_forward_by_a_length_with_nothing_from_the_model(app, dana):
    c, roof, _ = dana
    at, _ = visit(app, roof, 1, 10)
    r = propose(app, Talk(app, ids={"work_order_id": roof["id"]}), "move_visit", "תקדים את הביקור של מחר בשעה")
    assert "09:00" in str(card(r)["lines"]) and card(r)["ready"], r
