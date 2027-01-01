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


# ---- R9-R18 ----
@pytest.mark.parametrize("said, date, expect", [("תקבע ביקור אתמול בעשר", "yesterday", "המועד כבר עבר"), ("תקבע ביקור בשלושים ואחד בדצמבר בעשר", "dec31", "כמעט שנה")])
def test_r9_past_and_far_dates_are_said(app, dana, said, date, expect):
    c, roof, _ = dana
    today = datetime.now(IL).date()
    d = today - timedelta(days=1) if date == "yesterday" else today.replace(month=12, day=31)
    if date == "dec31" and (d - today).days <= 300:
        pytest.skip("December is near")
    r = propose(app, Talk(app, ids={"work_order_id": roof["id"]}), "schedule_visit", said, date=d.isoformat(), time="10:00")
    assert expect in r["say"] and not card(r)["ready"], r


def test_r10_no_button_without_a_price(app, dana):
    c, roof, _ = dana
    items = [{"kind": "labor", "description": "איטום", "amount": None}]
    r = propose(app, Talk(app, ids={"work_order_id": roof["id"]}), "draft_estimate", "תכין הצעה לאיטום", items=items)
    assert not card(r)["ready"] and "מחיר" in r["say"], r
    r = propose(app, Talk(app, ids={"work_order_id": roof["id"]}), "draft_estimate", "תכין הצעה לאיטום בלי מחיר", items=items)
    assert card(r)["ready"], r


def test_r11_the_same_card_twice_is_said_differently(app, dana):
    c, roof, _ = dana
    t = Talk(app, ids={"work_order_id": roof["id"]})
    first = propose(app, t, "record_note", "תרשום סולם", text="סולם")
    again = propose(app, t, "record_note", "נו, סולם", text="סולם", item_id=first["items"][0]["id"])
    assert again["say"] != first["say"], again["say"]


def test_r12_a_saved_name_is_not_a_new_customer(app, fake):
    customer(app, "רונית אברהם", "050-4444444")
    r = propose(app, Talk(app), "create_customer", "רונית אברהם, הטלפון 052-2223334", full_name="רונית אברהם", phone="052-2223334")
    assert card(r)["action"] == "update_customer" and card(r)["ready"], r


def test_r13_the_saved_phone_can_be_read(app):
    customer(app, "גיא סלע", "050-8888888")
    script(app).add([call("find_customer", query="גיא סלע")], [text("הטלפון: 050-8888888")])
    r = Talk(app).send("תן לי את הטלפון של גיא סלע")
    assert "050-8888888" in str(script(app).seen[-1][1][-1]) and "050-8888888" in r["say"], r


def test_r14_r17_a_cancelled_visit_is_said_and_a_new_date_offered(app, dana):
    c, roof, _ = dana
    visit(app, roof, 3, 10)
    t = Talk(app, ids={"work_order_id": roof["id"]})
    r = propose(app, t, "cancel_visit", "תבטל את הביקור")
    r = t.press(card(r)).json()
    r = propose(app, Talk(app, ids={"work_order_id": roof["id"]}), "move_visit", "תזיז את הביקור")
    assert "כבר בוטל" in r["say"] and "לקבוע מועד חדש" in r["say"] and not r["cards"], r


def test_r15_more_work_on_a_closed_job_is_a_new_job(app, fake):
    c = customer(app, "נועה שחר", "050-7777777")
    w = job(app, c, "הרכבת ארון")
    next(x for x in fake.tables["work_orders"] if x["id"] == w["id"])["status"] = "closed"
    r = propose(app, Talk(app, ids={"customer_id": c["id"]}), "add_change", "היא רוצה עוד משהו, תיקון מגירה")
    assert "לפתוח עבודה חדשה" in r["say"] and not r["cards"], r


def test_r18_one_question_mark():
    from app.services.agent.catalogue import FIELDS
    assert FIELDS["notifications"][2].count("?") == 1


# ---- F1-F6 ----
from app.services.agent import brain
from app.services.agent.spoken import Said


def now():
    return datetime(2027, 1, 1, 6, tzinfo=timezone.utc)  # Friday


@pytest.mark.parametrize("said, date_, time_, at", [
    ("תעביר את הביקור לחמישי בתשע", "2027-01-07", "09:00", "2027-01-07T07:00"),
    ("תעביר את הביקור ליום חמישי בתשע", "2027-01-07", "09:00", "2027-01-07T07:00"),
    ("בעשרה לראשון בארבע עשרה", "2027-01-10", "14:00", "2027-01-10T12:00"),
    ("ביום שלישי בין שמונה לעשר", "2027-01-05", "08:00", "2027-01-05T06:00"),
    ("תזיז את הביקור של מחר בעשר לאחת עשרה", "2027-01-02", "11:00", "2027-01-02T09:00"),
    ("ביום שלישי בשלוש", "2027-01-05", "15:00", "2027-01-05T13:00")])
def test_f1_f2_f4_dates_and_hours(said, date_, time_, at):
    got, question = Said([said], now()).when(date_, time_)
    assert got and got.startswith(at), (said, got, question)


def test_f2_the_old_hour_is_not_remembered_as_the_new_one():
    s = Said(["תזיז את הביקור של מחר בעשר לאחת עשרה"], now())
    s.remember()
    assert s.at.hour == 11, s.at


@pytest.mark.parametrize("action, said, args", [
    ("create_customer", "לקוח חדש יעקב כהן טלפון 052-7654321, אלנבי שלושים תל אביב", {"full_name": "יעקב כהן", "phone": "052-7654321"}),
    ("update_customer", "תעדכן לדנה כהן את הכתובת לאלנבי שלושים תל אביב", {}),
    ("open_job", "עבודה חדשה לדנה כהן, נזילה, אלנבי שלושים תל אביב", {"title": "נזילה"}),
    ("update_job", "תעדכן לדנה כהן את הכתובת לאלנבי שלושים תל אביב", {})])
def test_f5_an_address_with_a_number_in_words_is_kept(app, action, said, args):
    c = customer(app)
    w = job(app, c)
    ids = {"update_customer": {"customer_id": c["id"]}, "open_job": {"customer_id": c["id"]}, "update_job": {"work_order_id": w["id"]}}.get(action, {})
    extra = {"address": "אלנבי 30 תל אביב"} if action in ("create_customer", "update_customer") else {}
    r = propose(app, Talk(app), action, said, **ids, **args, **extra)
    assert "מה הכתובת" not in r["say"] and "מספר הבית" not in r["say"], r["say"]
    if extra:
        assert "אלנבי 30" in str(card(r)["lines"]), r


def test_zero_and_a_price_per_piece_are_asked(app, dana):
    c, roof, _ = dana
    for said, amount in (("הצעה: ברז אפס שקל", "0"), ("שלושה ברזים במאתיים כל אחד", "200")):
        r = propose(app, Talk(app, ids={"work_order_id": roof["id"]}), "draft_estimate", said, items=[{"kind": "part", "description": "ברז", "amount": amount}])
        assert not card(r)["ready"], (said, r)


@pytest.mark.parametrize("claim, blocked", [("הביקור בוטל.", True), ("המועד נקבע.", True), ("הטלפון עודכן.", True), ("הביקור כבר בוטל.", False), ("עוד לא נקבע מועד.", False)])
def test_claims(claim, blocked):
    assert bool(brain.CLAIMS.search(claim)) is blocked


# ---- G1-G7 ----
def test_g1_a_model_that_asks_by_itself_is_sent_back_to_propose(app, dana):
    c, roof, _ = dana
    script(app).add([text("אצל איזה לקוח התחלת לעבוד?")], [call("propose_start_work")])
    r = Talk(app, ids={"customer_id": c["id"]}).send("התחלתי את הגג")
    assert card(r)["action"] == "start_work" and card(r)["ready"], r
    assert brain.PROPOSE_NOW in str(script(app).seen[-1][1])


def test_g2_g3_job_words_settle_who_and_yes_is_accepted(app, fake):
    one = customer(app, "דנה כהן", "050-1111111")
    customer(app, "דנה לוי", "050-2222222")
    roof = job(app, one, "איטום גג")
    r = propose(app, Talk(app), "record_note", "אצל דנה, זאת עם איטום הגג, תרשום סולם", customer_id=one["id"], work_order_id=roof["id"], text="סולם")
    assert r["cards"] and "כמה לקוחות" not in r["say"], r


def test_g4_the_job_description_is_not_an_addition(app, dana):
    c, roof, _ = dana
    r = propose(app, Talk(app, ids={"work_order_id": roof["id"]}), "add_change", "תוסיף לפירוט העבודה דוד מאה חמישים ליטר", description="דוד מאה חמישים ליטר")
    assert card(r)["action"] == "update_job", r


def test_g6_an_answer_to_a_question_is_not_replaced(app):
    customer(app, "גיא סלע", "050-8888888")
    script(app).add([text("הטלפון שנשמר: 050-8888888")])
    r = Talk(app).send("תן לי את הטלפון של גיא סלע 050-8888888")
    assert "050-8888888" in r["say"], r


def test_g7_the_spoken_card_is_short_and_a_warning_is_said_once(app, dana):
    c, roof, _ = dana
    t = Talk(app, ids={"work_order_id": roof["id"]})
    first = propose(app, t, "schedule_visit", "תקבע ביקור ביום שבת בעשר", date="2027-01-09", time="10:00")
    second = propose(app, t, "schedule_visit", "ביום שבת באחת עשרה", date="2027-01-09", time="11:00", item_id=first["items"][0]["id"])
    assert first["say"].count("שימו לב") == 1 and "שימו לב" not in second["say"], (first["say"], second["say"])


def test_f3_a_relative_move_is_counted_from_the_visit(app, dana):
    c, roof, _ = dana
    at, _ = visit(app, roof, 1, 10)
    r = propose(app, Talk(app, ids={"work_order_id": roof["id"]}), "move_visit", "תדחה את הביקור בשלושים דקות", date=at.date().isoformat(), time="09:00")
    assert "10:30" in str(card(r)["lines"]), r
