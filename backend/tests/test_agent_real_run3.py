"""REAL_RUN_3 (H1-H19): the exact lines of the run and variations the exam does not have."""
from datetime import datetime, timedelta, timezone

import pytest

from app.services.agent.spoken import Said
from tests.agent_helpers import API, Talk, call, text
from tests.conftest import hdr
from tests.test_agent import app, customer, job, script  # noqa: F401
from tests.test_agent_actions import IL, propose, visit
from tests.test_agent_real_run import card, dana  # noqa: F401  (fixture)


def now():
    return datetime(2027, 1, 1, 6, tzinfo=timezone.utc)  # Friday


def hour_of(iso):
    return datetime.fromisoformat(iso).astimezone(IL).hour


@pytest.mark.parametrize("turns, time_, hour", [
    (["ביום שלישי בשבע", "בערב"], "19:00", 19), (["ביום שלישי בשבע", "בבוקר"], None, 7), (["ביום רביעי בשבע", "בערב"], None, 19),
    (["ביום שלישי בשלוש"], "03:00", 15), (["ביום חמישי בחמש"], "05:00", 17), (["ביום שלישי בתשע"], "21:00", 9), (["ביום שלישי באחת עשרה בלילה"], "23:00", 23)])
def test_h1_hours(turns, time_, hour):
    got, question = Said(turns, now()).when("2027-01-05" if "שלישי" in turns[0] else "2027-01-06" if "רביעי" in turns[0] else "2027-01-07", time_)
    assert got and hour_of(got) == hour, (turns, got, question)


@pytest.mark.parametrize("said", ["ביום שלישי בשלוש בלילה", "ביום שלישי בארבע לפנות בוקר"])
def test_h1_a_night_hour_is_confirmed(said):
    s = Said([said], now())
    got, question = s.when("2027-01-05", None)
    assert not got and "בטוח" in question, question
    s = Said([said, "כן"], now())
    s.sure = True
    assert s.when("2027-01-05", None)[0]


@pytest.mark.parametrize("said, total", [("הצעה חמש מאות פלוס מעמ", "500"), ("הצעת מחיר שבע מאות וחמישים", "750"),
                                         ("תכין לו הצעה של תשע מאות", "900"), ("תרשום הצעה אלף ושלוש מאות", "1300")])
@pytest.mark.parametrize("items", [None, [{"kind": "labor", "description": "עבודה", "amount": None}]])
def test_h2_one_amount_is_one_line(app, dana, said, total, items):
    c, roof, _ = dana
    r = propose(app, Talk(app, ids={"work_order_id": roof["id"]}), "draft_estimate", said, items=items)
    assert card(r)["ready"] and total in str(card(r)["lines"]), r


@pytest.mark.parametrize("said, total", [("תעשה לה הנחה, תוריד מאה", "350"), ("תוריד לה חמישים מההצעה", "400"), ("הוא רוצה יותר בזול, אלפיים ומאה", "2100"),
                                         ("זה יקר לו, תעשה שלוש מאות", "300")])
def test_h2_a_cheaper_estimate(app, dana, said, total):
    c, roof, _ = dana
    t = Talk(app, ids={"work_order_id": roof["id"]})
    first = propose(app, t, "draft_estimate", "הצעה ארבע מאות חמישים", items=[{"kind": "labor", "description": "איטום", "amount": "450"}])
    t.press(card(first))
    action = "withdraw_estimate" if "בזול" in said else "draft_estimate"
    r = propose(app, Talk(app, ids={"work_order_id": roof["id"]}), action, said)
    assert card(r)["action"] == "draft_estimate" and card(r)["ready"] and total in str(card(r)["lines"]), r


@pytest.mark.parametrize("said", ["למי עוד לא שלחתי הצעה?", "מה הכתובת של הבא?", "מתי תישלח תזכורת?", "ומה עם הגג, נקבע משהו?"])
def test_h3_a_question_is_answered(app, dana, said):
    c, roof, _ = dana
    customer(app, "דנה לוי", "050-2222222")
    script(app).add([call("customer_overview", customer_id=c["id"])], [text("עוד לא נשלחה הצעה, והתזכורת לא נקבעה. הביקור נקבע למחר.")])
    r = Talk(app).send(said)
    assert "התזכורת" in r["say"], r


@pytest.mark.parametrize("said", ["ההוא עם הדוד", "זאת עם הדוד"])
def test_h4_job_words_settle_it(app, fake, said):
    one = customer(app, "רונית אברהם", "050-1111111")
    customer(app, "גיא סלע", "050-2222222")
    w = job(app, one, "תיקון דוד")
    r = propose(app, Talk(app), "record_note", f"{said}, תרשום שצריך אטם", work_order_id=w["id"], text="צריך אטם")
    assert card(r)["ready"] and "רונית" in card(r)["title"], r


@pytest.mark.parametrize("said", ["תבטל לכולם מחר", "תבטל את כל הביקורים של מחר"])
def test_h5_all_of_a_day(app, dana, said):
    c, roof, tap = dana
    other = job(app, customer(app, "גיא סלע", "050-2222222"), "מזגן")
    visit(app, roof, 1, 10)
    visit(app, other, 1, 13)
    visit(app, tap, 4, 9)
    r = propose(app, Talk(app), "cancel_visit", said)
    assert len(r["items"]) == 2 and card(r)["sensitive"], r


@pytest.mark.parametrize("answer", ["בגג", "בברז"])
def test_h6_answering_which_job_keeps_the_note(app, dana, answer):
    c, roof, tap = dana
    t = Talk(app, ids={"customer_id": c["id"]})
    first = propose(app, t, "record_note", "תרשום שיש סדק ליד המרזב", text="יש סדק ליד המרזב")
    r = propose(app, t, "record_note", answer, text=answer, item_id=first["items"][0]["id"])
    assert "סדק" in str(card(r)["lines"]), r


@pytest.mark.parametrize("said, value", [("ששת הימים שתים עשרה", "ששת הימים 12"), ("שלושת השופטים ארבע", "שלושת השופטים 4")])
def test_h7_a_number_in_a_street_name(said, value):
    assert Said([said], now()).address(value) == (value, False)


@pytest.mark.parametrize("digits", ["052667", "0523215"])
def test_h8_digits_are_read_with_a_hyphen(app, digits):
    script(app).add([text(f"שמעתי {digits} בלבד. מה ההמשך?")])
    r = Talk(app).send(f"הטלפון {digits}")
    assert f"{digits[:3]}-{digits[3:]}" in r["say"], r["say"]


@pytest.mark.parametrize("said, title", [("היא רוצה עוד משהו, תיקון מגירה", "תיקון מגירה"), ("יש לה עוד עבודה, החלפת ידית", "החלפת ידית")])
def test_h10_a_new_job_for_the_customer_on_screen(app, fake, said, title):
    c = customer(app, "נועה שחר", "050-7777777")
    w = job(app, c, "הרכבת ארון")
    next(x for x in fake.tables["work_orders"] if x["id"] == w["id"])["status"] = "closed"
    r = propose(app, Talk(app, ids={"work_order_id": w["id"]}), "open_job", said, title=title)
    assert card(r)["ready"] and "נועה" in card(r)["title"], r


@pytest.mark.parametrize("said", ["לא, תחזיר אותו", "רגע, תחזירי את הביקור"])
def test_h12_undo_a_cancelled_visit(app, dana, said):
    c, roof, _ = dana
    at, _ = visit(app, roof, 3, 14)
    t = Talk(app, ids={"work_order_id": roof["id"]})
    t.press(card(propose(app, t, "cancel_visit", "תבטל את הביקור")))
    r = propose(app, Talk(app, ids={"work_order_id": roof["id"]}), "schedule_visit", said)
    assert card(r)["ready"] and f"{at:%d.%m.%Y}" in str(card(r)["lines"]) and "14:00" in str(card(r)["lines"]), r


@pytest.mark.parametrize("said", ["אני מאחר, תקוע בפקק", "אני תקועה, מתעכבת"])
def test_h13_late_with_no_name_is_the_next_visit(app, dana, said):
    c, roof, _ = dana
    at, _ = visit(app, roof, 1, 10)
    visit(app, job(app, customer(app, "גיא סלע", "050-2222222"), "מזגן"), 1, 15)
    t = Talk(app)
    first = propose(app, t, "move_visit", said)
    r = propose(app, t, "move_visit", "חצי שעה", item_id=first["items"][0]["id"])
    assert "10:30" in str(card(r)["lines"]) and "דנה" in card(r)["title"], r


@pytest.mark.parametrize("at_hour", [10, 23])
def test_h14_a_clash_is_said_first(app, dana, at_hour):
    c, roof, _ = dana
    other = job(app, customer(app, "גיא סלע", "050-2222222"), "מזגן")
    at, _ = visit(app, other, 3, at_hour)
    r = propose(app, Talk(app, ids={"work_order_id": roof["id"]}), "schedule_visit", f"תקבע ביקור ב-{at.day}.{at.month} בשעה {at_hour}:00",
                date=at.date().isoformat(), time=f"{at_hour}:00")
    assert "גיא" in r["say"], r["say"]


@pytest.mark.parametrize("said, day", [("שני העשירי בעשר", "2027-01-10"), ("ביום חמישי השמיני בינואר בעשר", "2027-01-08")])
def test_h15_a_weekday_that_is_not_that_date(said, day):
    got, question = Said([said], now()).when(day, "10:00")
    assert not got and "הוא לא" in question, (got, question)


@pytest.mark.parametrize("said", ["תזכיר לה יום לפני", "תשלח תזכורת יום לפני"])
def test_h16_too_late_for_the_day_before(app, dana, said):
    c, roof, _ = dana
    visit(app, roof, 0, 23)
    r = propose(app, Talk(app, ids={"work_order_id": roof["id"]}), "set_reminders", said, day_before=True)
    assert "מאוחר" in r["say"] and not card(r)["ready"], r


@pytest.mark.parametrize("said", ["בלי תזכורות", "תבטל את התזכורות"])
def test_h16_nothing_to_turn_off(app, dana, said):
    c, roof, _ = dana
    _, appt = visit(app, roof, 3, 10)
    assert app.put(f"{API}/appointments/{appt['id']}/reminders", json={"day_before": False, "hours_before": None}, headers=hdr()).status_code == 200
    r = propose(app, Talk(app, ids={"work_order_id": roof["id"]}), "set_reminders", said, day_before=False, hours_before=0)
    assert "אין תזכורות" in r["say"] and not r["cards"], r


@pytest.mark.parametrize("said", ["מה? לא שמעתי", "מה?"])
def test_h17_said_again_shorter(app, said):
    script(app).add([text("יש לך היום שני ביקורים. הראשון בעשר. השני בשלוש.")])
    t = Talk(app)
    t.send("מה יש היום")
    r = t.send(said)
    assert r["say"] == "אמרתי: יש לך היום שני ביקורים.", r["say"]


@pytest.mark.parametrize("said, action", [("כן, גם את השני", "schedule_visit"), ("אה, זה של דנה", "add_change")])
def test_h18_h19_a_yes_or_a_remark_starts_nothing(app, dana, said, action):
    c, roof, _ = dana
    t = Talk(app)
    t.turns.append({"who": "agent", "text": "נשמר: הערה. מה עוד?"})
    r = propose(app, t, action, said, work_order_id=roof["id"])
    assert not r["cards"] and not r["items"] and "מה לעשות" in r["say"], r


# ---- the follow-up points ----
@pytest.mark.parametrize("said, asks", [("מה הטלפון של דנה?", True), ("איפה דנה גרה?", True), ("מה הטלפון של דנה לוי?", False),
                                        ("מה הכתובת של הבא?", False), ("למי עוד לא שלחתי הצעה?", False)])
def test_h3_a_said_name_that_fits_two_is_asked(app, said, asks):
    customer(app)
    customer(app, "דנה לוי", "050-2222222")
    script(app).add([text("הטלפון הוא 050-1111111.")])
    r = Talk(app).send(said)
    assert ("דנה כהן" in r["say"] and "דנה לוי" in r["say"]) is asks, r["say"]


def test_h3_both_named_in_the_answer_is_an_answer(app):
    customer(app)
    customer(app, "דנה לוי", "050-2222222")
    script(app).add([call("find_customer", query="דנה")], [text("דנה כהן: 050-1111111, דנה לוי: 050-2222222.")])
    assert "050-2222222" in Talk(app).send("מה הטלפון של דנה?")["say"]


@pytest.mark.parametrize("said, lost", [
    ("גיא סלע, תעדכן כתובת הרצל 5 ותקבע לו ביקור ביום שלישי בעשר", "תקבע"),
    ("תעדכן לגיא סלע את הכתובת להרצל 5, ואז תרשום שיש לו כלב", "כלב"),
    ("לגיא סלע כתובת חדשה הרצל 5, תכין לו הצעה של מאתיים", "הצעה")])
def test_h5_the_second_action_is_quoted_back(app, said, lost):
    c = customer(app, "גיא סלע", "050-2222222")
    job(app, c, "מזגן")
    r = propose(app, Talk(app), "update_customer", said, customer_id=c["id"], address="הרצל 5")
    assert "עוד לא רשמתי" in r["say"] and lost in r["say"].split("אמרו לי")[0], r["say"]


def test_h5_nothing_is_quoted_when_all_was_recorded(app):
    c = customer(app, "גיא סלע", "050-2222222")
    w = job(app, c, "מזגן")
    script(app).add([call("propose_update_customer", customer_id=c["id"], address="הרצל 5"), call("propose_record_note", work_order_id=w["id"], text="יש כלב")])
    r = Talk(app).send("תעדכן לגיא סלע את הכתובת להרצל 5, ותרשום שיש כלב")
    assert "עוד לא רשמתי" not in r["say"], r["say"]


@pytest.mark.parametrize("status", ["completed", "closed"])
def test_s127_a_visit_that_would_be_refused_gets_no_ready_card(app, fake, status):
    c = customer(app, "יוסי מזרחי", "050-4444444")
    w = job(app, c, "התקנת מזגן")
    next(x for x in fake.tables["work_orders"] if x["id"] == w["id"])["status"] = status
    r = propose(app, Talk(app, ids={"work_order_id": w["id"]}), "schedule_visit", "טוב, אז ביום שלישי בעשר", date=(datetime.now(IL) + timedelta(days=4)).date().isoformat(), time="10:00")
    assert not r["cards"] and "אין עבודה פתוחה" in r["say"], r


def test_s161_no_prices_is_not_zero(app, fake):
    c = customer(app)
    w = job(app, c)
    row = next(x for x in fake.tables["work_orders"] if x["id"] == w["id"])
    row.update(status="completed", completed_at=datetime.now(timezone.utc).isoformat())
    script(app).add([call("collected", period="השנה")], [text("הרווחת 0 ₪.")])
    r = Talk(app).send("כמה הרווחתי השנה?")
    assert "לא רשומים סכומים" in r["say"], r["say"]


@pytest.mark.parametrize("said", ["משה לא קיבל את ההודעה, תשלח לו שוב את הקישור", "הקישור לא נפתח לו, תשלח מחדש", "זה לא הגיע, תשלח שוב"])
def test_h11_send_again_is_the_job_on_screen(app, said):
    c = customer(app, "משה לוי", "050-3333333")
    paint, other = job(app, c, "צביעת הסלון"), job(app, c, "תיקון תריס")
    r = propose(app, Talk(app, ids={"work_order_id": paint["id"]}), "send_link", said, work_order_id=other["id"])
    assert card(r)["ready"] and paint["id"] in str(card(r)["page"]), r


@pytest.mark.parametrize("extra", ["נזילה", "רוצה מטבח חדש"])
def test_h9_unassigned_words_are_kept_and_offered(app, extra):
    t = Talk(app)
    r = propose(app, t, "create_customer", f"לקוח חדש משה לוי, טלפון 052-7654321, הגפן חמש, {extra}", full_name="משה לוי", phone="052-7654321", address="הגפן 5")
    assert extra in str(card(r)["lines"]), r
    r = t.send("נכון")
    assert extra in r["say"] and "לפתוח לו עבודה" in r["say"], r["say"]


def test_h9_a_title_from_the_model_is_a_job(app):
    r = propose(app, Talk(app), "create_customer", "לקוח חדש משה לוי, טלפון 052-7654321, הגפן חמש, ריח של גז", full_name="משה לוי", phone="052-7654321",
                address="הגפן 5", title="ריח של גז")
    assert card(r)["action"] == "open_job", r


@pytest.mark.parametrize("said, value", [("העבודה בבנים שמונה", "הבנים 8"), ("זה ברחוב מהגפן שתים", "הגפן 2"), ("לאלון שבע", "האלון 7")])
def test_h7_the_streets_real_form_from_the_model_is_accepted(said, value):
    assert Said([said], now()).address(value) == (value, False)


def test_h3_the_answer_to_which_one_settles_it(app):
    customer(app)
    customer(app, "דנה לוי", "050-2222222")
    customer(app, "משה לוי", "050-3333333")
    script(app).add([text("עוד לא קבעתם.")], [text("אצל דנה לוי ביום שלישי בתשע.")])
    t = Talk(app)
    assert "למי הכוונה" in t.send("מתי אני אצל דנה?")["say"]
    assert "בתשע" in t.send("לוי")["say"]
