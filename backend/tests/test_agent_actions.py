"""Every action with a target: which customer, job or visit is picked when more than one fits, and the profile by voice. Scripted model."""
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from app.services.agent import pick
from app.services.agent.spoken import day_he
from tests.agent_helpers import Talk, call, text
from tests.conftest import hdr
from tests.test_agent import app, customer, job, script  # noqa: F401 (app is a fixture)

IL = ZoneInfo("Asia/Jerusalem")


def visit(app, w, days, hour, kind="work"):
    at = (datetime.now(timezone.utc).astimezone(IL) + timedelta(days=days)).replace(hour=hour, minute=0, second=0, microsecond=0)
    r = app.post(f"/api/v1/work-orders/{w['id']}/appointments", json={"kind": kind, "starts_at": at.isoformat()}, headers=hdr())
    assert r.status_code == 201, r.text
    return at, r.json()


@pytest.fixture
def two(app):
    """דנה כהן with one job and two future visits."""
    c = customer(app)
    w = job(app, c)
    first, second = visit(app, w, 3, 10), visit(app, w, 5, 14)
    return c, w, first, second


def propose(app, talk, action, said, **args):
    script(app).add([call(f"propose_{action}", **args)])
    out = talk.send(said)
    script(app).steps.clear()  # some words are decided without the model
    return out


@pytest.mark.parametrize("action", pick.VISIT)
def test_two_visits_are_asked_by_weekday_date_and_hour(app, two, action):
    c, w, (a, _), (b, _) = two
    r = propose(app, Talk(app), action, "תטפל בביקור של דנה כהן", work_order_id=w["id"])
    assert "לאיזה התכוונתם" in r["say"] and not r["cards"][0]["ready"]
    for at in (a, b):
        assert day_he(at.date()) in r["say"] and f"{at:%H:%M}" in r["say"], r["say"]
    assert r["items"][0]["missing"] == ["איזה ביקור"]


@pytest.mark.parametrize("words", ["השני", "את השני", "של השעה ארבע עשרה", "שבשעה שתיים", "השני בבקשה"])
def test_the_answer_picks_the_visit(app, two, words):
    c, w, _, (b, appt) = two
    t = Talk(app)
    r = propose(app, t, "cancel_visit", "תבטל את הביקור של דנה כהן", work_order_id=w["id"])
    r = propose(app, t, "cancel_visit", words, item_id=r["items"][0]["id"])
    assert r["cards"], r["say"]
    assert any(appt["id"] in str(call_) for call_ in r["cards"]) or f"{b:%H:%M}" in str(r["cards"][0]), r["cards"]


def test_the_weekday_picks_the_visit_and_the_model_cannot_pick_alone(app, two):
    c, w, (a, appt_a), (b, appt_b) = two
    r = propose(app, Talk(app), "cancel_visit", "תבטל את הביקור של דנה כהן", work_order_id=w["id"], appointment_id=appt_b["id"])
    assert not r["cards"][0]["ready"] and "לאיזה התכוונתם" in r["say"]
    r = propose(app, Talk(app), "cancel_visit", f"תבטל לדנה כהן את הביקור של יום {'שני שלישי רביעי חמישי שישי שבת ראשון'.split()[b.weekday()]}", work_order_id=w["id"])
    assert f"{b:%H:%M}" in str(r["cards"][0]), r


def test_move_keeps_the_hour_and_the_new_day_does_not_choose_the_visit(app, two):
    c, w, (a, _), (b, _) = two
    new = (b + timedelta(days=1)).date()
    t = Talk(app)
    r = propose(app, t, "move_visit", f"תזיז לדנה כהן את הביקור לתאריך {new.day}.{new.month}", work_order_id=w["id"], date=new.isoformat())
    assert "לאיזה התכוונתם" in r["say"]
    r = propose(app, t, "move_visit", "הראשון", item_id=r["items"][0]["id"])
    assert r["cards"], r["say"]
    assert day_he(new) in str(r["cards"][0]) and f"{a:%H:%M}" in str(r["cards"][0]), r["cards"]


def test_one_visit_is_taken_without_asking(app):
    c = customer(app)
    w = job(app, c)
    visit(app, w, 2, 9)
    r = propose(app, Talk(app), "cancel_visit", "תבטל את הביקור של דנה כהן", work_order_id=w["id"])
    assert r["cards"], r["say"]


def test_two_jobs_are_asked_and_the_title_or_the_screen_picks(app):
    c = customer(app)
    one, other = job(app, c, "דוד שמש"), job(app, c, "נזילה במטבח")
    r = propose(app, Talk(app), "update_job", "תעדכן לדנה כהן את תיאור העבודה: להביא סולם", work_order_id=one["id"], description="להביא סולם")
    assert "דוד שמש" in r["say"] and "נזילה במטבח" in r["say"] and not r["cards"][0]["ready"]
    t = Talk(app)
    r = propose(app, t, "update_job", "תעדכן לדנה כהן בעבודה של הנזילה: להביא סולם", work_order_id=one["id"], description="להביא סולם")
    assert r["cards"] and r["cards"][0]["title"], r["say"]
    assert other["id"] in r["cards"][0]["page"], r["cards"]
    r = propose(app, Talk(app, ids={"work_order_id": one["id"]}), "update_job", "תעדכן את תיאור העבודה: להביא סולם", work_order_id=one["id"], description="להביא סולם")
    assert one["id"] in r["cards"][0]["page"], r


def test_a_named_customer_beats_the_screen_and_nothing_is_carried_over(app):
    dana, avi = customer(app), customer(app, "אבי פרץ", "050-3333333")
    wd, wa = job(app, dana), job(app, avi)
    visit(app, wd, 3, 10)
    at, _ = visit(app, wa, 4, 12)
    t = Talk(app, ids={"work_order_id": wd["id"]})
    script(app).add([call("propose_cancel_visit", work_order_id=wd["id"])], [call("propose_cancel_visit", work_order_id=wa["id"])])
    r = t.send("תבטל את הביקור של אבי פרץ")
    assert "אבי פרץ" in str(r["cards"][0]) and "דנה" not in str(r["cards"][0]), r


def test_nothing_to_do_is_said_once_with_the_next_step(app):
    c = customer(app)
    w = job(app, c)
    for action in ("cancel_visit", "withdraw_estimate", "cancel_change", "revoke_permission", "apply_permission", "close_job"):
        r = propose(app, Talk(app), action, "תבטל לדנה כהן", work_order_id=w["id"])
        assert "אצל דנה כהן. " in r["say"] and r["cards"] == [] and r["items"] == [], (action, r["say"])


def test_visits_shown_to_the_model_carry_weekday_date_and_hour(app, two):
    c, w, (a, _), _ = two
    script(app).add([call("customer_overview", customer_id=c["id"])], "יש שני ביקורים")
    Talk(app).send("מה עם דנה כהן")
    assert f"{day_he(a.date())} ב-{a:%H:%M}" in str(script(app).seen[-1][1]), "overview without weekday"


# ---- the profile by voice ----
def profile(app):
    return app.get("/api/v1/profile", headers=hdr()).json()


def say_profile(app, t, said, **args):
    r = propose(app, t, "set_profile", said, **args)
    assert r["cards"], (said, r["say"])
    return r


def save(app, t, r):
    return t.send("אישור המחיקה") if r["cards"][0].get("sensitive") else t.send("נכון")


@pytest.mark.parametrize("said, args, field, value", [
    ("קוראים לי שחר לוי", {"full_name": "שחר לוי"}, "full_name", "שחר לוי"),
    ("שם העסק אינסטלציה לוי", {"business_name": "אינסטלציה לוי"}, "business_name", "אינסטלציה לוי"),
    ("הטלפון שלי אפס חמש שתיים אחת שתיים שלוש ארבע חמש שש שבע", {"phone": "0521234567"}, "phone", "0521234567"),
    ("המייל שלי אבי שטרודל ג'ימייל נקודה קום", {"owner_email": "avi@gmail.com"}, "owner_email", "avi@gmail.com"),
    ("אני עוסק פטור", {"vat_mode": "exempt"}, "vat_mode", "exempt"),
    ("אני עוסק מורשה", {"vat_mode": "add"}, "vat_mode", "add"),
    ("יש אצלי ביקורי אבחון", {"diagnosis_enabled": True}, "diagnosis_enabled", True),
    ("בלי ביקורי אבחון", {"diagnosis_enabled": False}, "diagnosis_enabled", False),
    ("כן, אני רוצה התראות", {"notifications": True}, "notifications", True),
    ("איש קשר לנגישות זה רונית כהן, טלפון אפס חמש ארבע אחת אחת אחת אחת אחת אחת אחת",
     {"a11y_contact_name": "רונית כהן", "a11y_contact_phone": "0541111111"}, "a11y_contact_phone", "0541111111"),
])
def test_every_profile_field_by_voice_changes_only_itself(app, said, args, field, value):
    full = {"full_name": "דוד מזרחי", "phone": "0500000000", "business_name": "מזרחי", "a11y_contact_name": "דוד מזרחי",
            "a11y_contact_phone": "0500000000", "a11y_contact_email": "d@mizrahi.co.il", "website": "https://mizrahi.co.il"}
    assert app.put("/api/v1/profile", json=full, headers=hdr()).status_code == 200
    before = profile(app)
    t = Talk(app, screen="profile")
    save(app, t, say_profile(app, t, said, **args))
    after = profile(app)
    assert (str(after[field]).replace("-", "") if "phone" in field else after[field]) == value, after
    touched = {field, "updated_at", "missing"} | ({"a11y_contact_name"} if "a11y_contact_name" in args else set())
    assert {k: v for k, v in after.items() if k not in touched} == {k: v for k, v in before.items() if k not in touched}


def test_several_profile_fields_in_one_breath_then_the_next_step(app, fake):
    fake.tables["profiles"] = [p for p in fake.tables["profiles"] if p["full_name"] is None]  # a new user
    t = Talk(app, screen="profile")
    r = say_profile(app, t, "אני דוד מזרחי, העסק מזרחי אינסטלציה, טלפון אפס חמש שתיים אחת שתיים שלוש ארבע חמש שש שבע, עוסק מורשה, כן להתראות, והמייל avi@gmail.com",
                    notifications=True, owner_email="avi@gmail.com", full_name="דוד מזרחי", business_name="מזרחי אינסטלציה", phone="0521234567", vat_mode="add")
    r = save(app, t, r)
    assert "הצעד הבא" in r["say"], r["say"]
    p = profile(app)
    assert (p["full_name"], p["business_name"], p["phone"].replace("-", "")) == ("דוד מזרחי", "מזרחי אינסטלציה", "0521234567")


def test_delete_an_optional_field_needs_a_press_word_and_the_rest_stays(app):
    app.put("/api/v1/profile", json={"full_name": "דוד מזרחי", "business_name": "מזרחי", "phone": "0500000000"}, headers=hdr())
    t = Talk(app, screen="profile")
    r = say_profile(app, t, "תמחק את שם העסק", clear=["business_name", "phone"])  # the phone was not asked to be removed
    assert r["cards"][0]["sensitive"]
    t.send("נכון")
    assert profile(app)["business_name"] == "מזרחי", "deleting is by press only"
    assert t.press(r["cards"][0]).status_code == 200
    assert profile(app)["business_name"] is None and profile(app)["phone"] == "0500000000"


def test_website_is_typed_and_the_rest_is_kept(app):
    t = Talk(app, screen="profile")
    r = say_profile(app, t, "אני דוד מזרחי, ואתר האינטרנט שלי מזרחי נקודה קום", full_name="דוד מזרחי")
    assert "מקלידים" in r["say"]
    script(app).add([text("בסדר")])
    r = Talk(app, screen="profile").send("תוסיף את אתר האינטרנט שלי")
    assert "מקלידים" in r["say"]


def test_the_saved_profile_is_in_what_the_model_sees(app):
    app.put("/api/v1/profile", json={"full_name": "דוד מזרחי", "phone": "0521234567"}, headers=hdr())
    script(app).add([text("הטלפון שרשום: 0521234567")])
    r = Talk(app, screen="profile").send("איזה טלפון רשום אצלי?")
    seen = str(script(app).seen[-1][1]).replace("-", "")
    assert "0521234567" in seen and "0521234567" in r["say"].replace("-", "")


def test_the_accessibility_contact_can_be_me(app):
    app.put("/api/v1/profile", json={"full_name": "דוד מזרחי", "phone": "0500000000", "a11y_contact_name": "רונית כהן",
                                     "a11y_contact_phone": "0541111111", "a11y_contact_email": "r@x.co.il"}, headers=hdr())
    t = Talk(app, screen="profile")
    save(app, t, say_profile(app, t, "איש הקשר לנגישות זה אני", a11y_contact_name="דוד מזרחי", a11y_contact_phone="0500000000"))
    p = profile(app)
    assert (p["a11y_contact_name"], p["a11y_contact_phone"].replace("-", ""), p["a11y_contact_email"]) == ("דוד מזרחי", "0500000000", "r@x.co.il")
