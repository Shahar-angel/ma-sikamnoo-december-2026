"""What the owner's trial broke (1.1.2027): dates as Israelis say them, date and hour across turns, addresses, names, phones, and no loops.
The live transcript spells every number as a word; the sentences marked REAL are from real GPT-Live audio."""
from datetime import datetime, timezone

import pytest

from app.agents import hebrew as H
from app.services.agent.spoken import DATE_QUESTION, Said
from tests.agent_helpers import API, Script, Talk, call, live_on
from tests.conftest import hdr
from tests.test_agent import customer, job

NOW = datetime(2027, 1, 1, 7, 0, tzinfo=timezone.utc)  # Friday 09:00 in Israel


def said(*turns):
    return Said(list(turns), NOW)


def local(iso):
    return H.to_local(datetime.fromisoformat(iso)).strftime("%d.%m %H:%M")


@pytest.mark.parametrize("words", [
    "עשירי לינואר", "העשירי לראשון", "10 לראשון", "10-01-2027", "10.01.2027", "10/1", "העשירי בחודש", "ביום ראשון ה-10 בינואר",
    "ביום ראשון העשירי לראשון", "ביום ראשון העשירי", "ב-10/1", "ב-10-01-2027", "ב-10.01", "עשרה בינואר", "ה-10 לינואר", "בעשרה לחודש", "לעשירי לינואר אלפיים עשרים ושבע",
    "לעשירי לראשון", "לא ,לא בשלישי לינואר , בעשירי לינואר", "לא ביום ראשון הקרוב, בעשירי", "בתאריך 10", "ביום ראשון ה-10"])
def test_the_tenth_of_january_however_it_is_said(words):
    got, ask = said(f"תקבע {words} בעשר בבוקר").when("2027-01-10", "10:00")
    assert ask is None and local(got) == "10.01 10:00", (words, ask)


@pytest.mark.parametrize("words", ["עשירי לינואר", "העשירי לראשון", "ביום ראשון העשירי לראשון", "10-01-2027"])
def test_the_rules_read_it_too_when_the_model_gives_nothing_or_the_wrong_day(words):
    for model in (None, "2027-01-03"):
        got, ask = said(f"{words} בעשר בבוקר").when(model, "10:00")
        assert ask is None and local(got) == "10.01 10:00", (model, ask)


@pytest.mark.parametrize("words,hour", [
    ("בשעה עשר בבוקר", "10:00"), ("בשעה ארבע וחצי אחרי הצהריים", "16:30"), ("בשעה שמונה ורבע בבוקר", "08:15"), ("ברבע לעשר", "09:45"),
    ("בצהריים", "12:00"), ("באחת בצהריים", "13:00"), ("בשמונה בערב", "20:00"), ("עשר וחצי", "10:30"), ("ב-14:30", "14:30"),
    ("בארבע עשרה ועשרים דקות", "14:20"), ("בשבע בערב", "19:00")])
def test_hours_as_said(words, hour):
    got, ask = said(f"ביום ראשון העשירי לינואר {words}.").when("2027-01-10", hour)
    assert ask is None and local(got) == f"10.01 {hour}", ask


@pytest.mark.parametrize("words,model_date,model_time", [
    ("תקבע לה ביקור", "2027-01-10", "10:00"), ("תקבע ביום ראשון", "2027-01-12", "10:00"), ("תקבע בעשירי לינואר", "2027-01-11", None),
    ("מחר", "2027-01-10", "10:00")])
def test_a_date_nobody_said_is_never_taken(words, model_date, model_time):
    got, _ = said(words).when(model_date, model_time)
    assert got is None or local(got).split()[0] != f"{model_date[8:]}.{model_date[5:7]}"


def test_an_hour_nobody_said_is_never_taken_and_seven_is_still_asked():
    assert said("ביום ראשון בעשירי").when("2027-01-10", "11:00") == (None, "יום ראשון 10.01.2027. באיזו שעה?")
    assert said("בעשירי לינואר בשבע").when("2027-01-10", "07:00")[1] == "יום ראשון 10.01.2027. בשבע בבוקר או בערב?"


def test_a_past_moment_says_which_date_was_understood():
    assert said("ב-1.1.2026 בעשר בבוקר").when(None, "10:00")[1] == "המועד כבר עבר: הבנתי יום חמישי 01.01.2026. לאיזה תאריך?"
    assert "הבנתי יום שישי 01.01.2027 ב-08:00" in said("היום בשמונה בבוקר").when("2027-01-01", "08:00")[1]


def test_a_new_date_or_hour_replaces_the_remembered_one():
    s = said("בעשירי לינואר בעשר בבוקר", "בעצם בשנים עשר לינואר")
    s.day, s.at = datetime(2027, 1, 10).date(), datetime(2027, 1, 1, 10).time()
    assert local(s.when("2027-01-12", None)[0]) == "12.01 10:00"
    s = said("בעשירי לינואר בעשר בבוקר", "לא, באחת עשרה")
    s.day, s.at = datetime(2027, 1, 10).date(), datetime(2027, 1, 1, 10).time()
    assert local(s.when(None, "11:00")[0]) == "10.01 11:00"


def test_a_bare_number_answers_the_date_question():
    got, ask = said("תקבע בעשר בבוקר", "עשרה").when("2027-01-10", None)
    assert ask is None and local(got) == "10.01 10:00"
    assert DATE_QUESTION == "לאיזה תאריך?"


@pytest.mark.parametrize("spoken_,written", [
    ("הכתובת היא רחוב הרצל שלוש עשרה, דירה ארבע, תל אביב", "הרצל 13, דירה 4, תל אביב"), ("ויצמן ארבעים וחמש בחולון", "ויצמן 45, חולון"),
    ("הרצל 13", "הרצל שלוש עשרה"), ("רחוב הגפן בחיפה", "הגפן, חיפה"), ("ז'בוטינסקי שבע", "ז'בוטינסקי 7")])
def test_addresses_compare_numbers_as_numbers(spoken_, written):
    assert said(spoken_).address(written) == (written, False)


def test_an_unverified_house_number_does_not_wipe_the_address():
    assert said("הוא גר ברחוב הרצל בחיפה").address("הרצל 13, חיפה") == ("הרצל , חיפה", True)
    assert said("תפתח לקוח חדש").address("ביאליק 7") == (None, False)


def test_names_phones_numbers_email_as_spoken():
    assert said("לקוח חדש יעקב כהנא").name("יעקב כהנה") and not said("לקוח חדש יעקב").name("משה")
    real = "לקוח חדש, יעקב כהן, טלפון אפס חמש אפס שבע שבע שבע חמש אפס חמש אחת"
    assert said(real).phone("0507775051") == "050-7775051"
    assert said("אפס חמש ארבע", "שלוש שלוש שלוש", "ארבעים וארבע ארבעים וארבע").phone("054-3334444") == "054-3334444"
    assert said("אפס חמש ארבע", "שלוש שלוש").phone("054-3334444") is None
    assert said("חצי שעה").number(30) == 30 and said("שעה וחצי").number(90) == 90 and said("שעתיים לפני").number(2, hours=True) == 2
    assert said("שלוש מאות חמישים שקל").amount("350") == "350.00" and said("אלף וחצי").amount("1500") == "1500.00" and said("אלף").amount("1500") is None
    assert said("המייל avi חמש @gmail.com").email("avi5@gmail.com")


# ---- through the whole turn ----
@pytest.fixture
def app(client):
    return live_on(client, Script())


def propose(app, t, words, action, **args):
    app.app.state.agent_model.add([call(f"propose_{action}", **args)])
    out = t.send(words)
    app.app.state.agent_model.steps.clear()  # some words are decided without the model
    return out


def test_the_owners_scenario_over_several_turns(app, fake, monkeypatch):
    import app.api.agent as api_agent

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW

    monkeypatch.setattr(api_agent, "datetime", Clock)
    w = job(app, customer(app))
    t = Talk(app)
    r = propose(app, t, "תקבע ביקור לדנה כהן לעשירי לינואר אלפיים עשרים ושבע", "schedule_visit", work_order_id=w["id"], date="2027-01-10", visit_kind="work")
    assert r["say"].endswith("יום ראשון 10.01.2027. באיזו שעה?") and {"label": "תאריך", "value": "יום ראשון 10.01.2027", "money": False} in r["cards"][0]["lines"]
    r = propose(app, t, "בשעה עשר בבוקר", "schedule_visit", work_order_id=w["id"], time="10:00")
    assert r["cards"][0]["ready"] and "מועד: יום ראשון 10.01.2027 ב-10:00" in r["say"]
    r = propose(app, t, "לא, באחת עשרה", "schedule_visit", work_order_id=w["id"], time="11:00")
    assert "יום ראשון 10.01.2027 ב-11:00" in r["say"]


def test_the_same_question_is_never_asked_three_times(app, fake):
    w = job(app, customer(app))
    t = Talk(app, ids={"work_order_id": w["id"]})
    says = [propose(app, t, words, "schedule_visit", work_order_id=w["id"], visit_kind="work")["say"] for words in ("תקבע ביקור", "נו", "אמרתי", "די", "שוב")]
    assert len(set(says)) == len(says) and "בכרטיס" in says[1]


def test_a_refused_name_repeated_by_the_model_goes_on_the_card(app, fake):
    t = Talk(app)
    r = propose(app, t, "לקוח חדש", "create_customer", full_name="ז'אן קלוד")
    assert "full_name" in [m["key"] for m in r["cards"][0]["missing"]]
    r = propose(app, t, "קוראים לו ככה וככה", "create_customer", full_name="ז'אן קלוד")
    assert any(line.get("key") == "full_name" for line in r["cards"][0]["lines"])
    r = propose(app, t, "טלפון", "create_customer", phone="050-1234567")  # a phone is never taken without support
    r = propose(app, t, "נו, הטלפון", "create_customer", phone="050-1234567")
    assert "050-1234567" not in str(r)


def test_a_partial_address_is_kept_and_only_the_number_is_asked(app, fake):
    t = Talk(app)
    r = propose(app, t, "לקוח חדש רון, אפס חמש אפס אחת שתיים שלוש ארבע חמש שש שבע, ברחוב הרצל", "create_customer", full_name="רון", phone="050-1234567", address="הרצל 13")
    assert r["say"].endswith("מה מספר הבית?") and not r["cards"][0]["ready"]
    r = propose(app, t, "שלוש עשרה", "create_customer", address="הרצל 13")
    assert r["cards"][0]["ready"] and app.post(f"{API}/agent/approve", json={"id": r["cards"][0]["id"], "rev": r["cards"][0]["rev"]}, headers=hdr()).status_code == 200
    assert fake.tables["customers"][0]["address"] == "הרצל 13"


def test_the_profile_screen_gets_its_own_greeting(app, fake):
    assert "כאן הפרופיל שלכם" in Talk(app, screen="profile").send(start=True)["say"]
