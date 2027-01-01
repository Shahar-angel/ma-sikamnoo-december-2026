"""Subjects that are not the app's: a fixed sentence and the next step, no model call for the obvious ones, three in a row end a live conversation."""
import uuid

import pytest

from app.services.agent import brain, guide
from tests.conftest import A, hdr
from tests.agent_helpers import Script, Talk, call, live_on, text
from tests.test_agent import app, customer, job, script  # noqa: F401

OFF = ("ספר לי בדיחה", "תספרי בדיחה טובה", "תצחיק אותי", "תכתוב לי שיר", "כתוב לי קוד בפייתון", "תשיר לי משהו", "מי ניצח אתמול בכדורגל", "תוצאות הליגה",
       "למי להצביע", "מה דעתך על הבחירות", "תן לי מתכון לעוגה", "איך מבשלים אורז", "מה ההורוסקופ", "מה בירת צרפת", "מי המציא את הגלגל", "תמליץ לי על סרט")
WORK = ("הגשם דוחה את הביקור", "עבודה במגרש כדורגל", "תרשום שהלקוח אוהב בדיחות", "תקליט הערה: מתכון לתערובת טיח", "מי המציא את המחיר הזה, תעדכן",
        "איזה סרט איטום להזמין מהספק", "ספר לי בדיחה על דנה", "תכתוב לה שיר ותשלח", "מתכון לדבק, לרשום אצל כהן", "הלקוח לא משלם, מה לעשות",
        "תמליץ לי על מחיר", "למי להצביע אצל 050-1111111")


def _app(app):
    return live_on(app, Script())


@pytest.mark.parametrize("said", OFF)
def test_an_obvious_unrelated_request_costs_no_model_call(app, said):
    _app(app)
    job(app, customer(app))
    r = Talk(app).send(said)
    assert r["off_topic"] and brain.HERE[0] in r["say"] and r["say"].endswith("?") and "דנה כהן" in r["say"] and not script(app).seen, (said, r["say"])


@pytest.mark.parametrize("said", WORK)
def test_anything_tied_to_the_work_reaches_the_model(app, said):
    _app(app)
    job(app, customer(app))
    script(app).add([text("בסדר.")])
    r = Talk(app).send(said)
    assert not r["off_topic"], (said, r["say"])


def test_the_models_signal_is_one_call_the_words_are_varied_and_an_open_card_stays(app):
    _app(app)
    w = job(app, customer(app))
    t = Talk(app)
    script(app).add([call("off_topic"), text("הנה תשובה ארוכה על הנושא")], [text("לא צריך להגיע לכאן")])
    first = t.send("מה אתה חושב על החיים ביקום")
    assert first["off_topic"] and "תשובה ארוכה" not in first["say"] and first["usage"]["calls"] == 1, first
    second = t.send("ספר לי בדיחה")
    assert brain.BACK[1] in second["say"] and len(brain.BACK[1]) < len(brain.HERE[0]), second["say"]
    script(app).steps[:] = [[call("propose_record_note", work_order_id=w["id"], text="להביא סולם")]]
    t.screen, t.ids = "job", {"work_order_id": w["id"]}
    noted = t.send("תרשום להביא סולם")
    assert noted["cards"], noted["say"]
    r = t.send("תשיר לי")
    assert r["cards"] and "מחכה לכם" in r["say"], r["say"]


def test_greeting_thanks_and_danger_are_not_unrelated(app):
    _app(app)
    job(app, customer(app))
    t = Talk(app)
    for said, sub in (("מה שלומך?", "תודה, הכול טוב"), ("תודה רבה", "בשמחה"), ("הצילו, התחשמלתי", "101")):
        r = t.send(said)
        assert sub in r["say"] and not r["off_topic"] and not script(app).seen, (said, r["say"])


def test_three_unrelated_in_a_row_end_a_live_conversation_and_only_a_live_one(app):
    _app(app)
    job(app, customer(app))
    t = Talk(app)
    assert not any(t.send(said).get("hangup") for said in ("ספר לי בדיחה", "תשיר לי", "מי ניצח בכדורגל", "מה ההורוסקופ"))  # typed: never closed
    import jwt
    user = jwt.decode(hdr(A)["Authorization"].split()[1], options={"verify_signature": False})["sub"]
    app.app.state.live.active[user] = ("ours", "sid", type("Timer", (), {"cancel": lambda self: None})())
    got = [t.send(said).get("hangup", False) for said in ("ספר לי בדיחה", "תשיר לי", "מה המצב אצל דנה כהן?", "מי ניצח בכדורגל", "מה ההורוסקופ", "תצחיק אותי")]
    assert got == [False, False, False, False, False, True], got
    assert "אני כאן כשתרצו" in t.last["say"]
    app.app.state.live.active.clear()


@pytest.mark.parametrize("full, name", [("יוסי כהן", "יוסי"), ('ד"ר רות לוי', "רות"), ("אדון משה", "משה"), ("שרה לאה גולד", "שרה"), ("יוסי שיפוצים", ""),
                                        ('כהן ובניו בע"מ', ""), ("", ""), (None, ""), ("1234", ""), ("<b>x</b>", ""), ("Dan Cohen", "Dan")])
def test_only_a_plain_first_name_is_ever_said(full, name):
    assert guide.first_name({"full_name": full}) == name


def test_the_name_opens_the_conversation_once_in_every_channel(app):
    _app(app)
    job(app, customer(app))
    name = "יוסי"
    assert app.put("/api/v1/profile", json={"full_name": "יוסי כהן", "phone": "050-9999999"}, headers=hdr(A)).status_code == 200
    t = Talk(app)
    assert t.send(start=True)["say"].startswith(f"שלום {name}.")
    assert name not in t.send("שלום")["say"] and name not in t.send("מה עכשיו?")["say"]
    assert Talk(app).send("מה עכשיו?")["say"].startswith(f"{name}, ")  # typed or recorded, with no greeting before
    assert app.get("/api/v1/agent/guide?screen=home", headers=hdr(A)).json()["text"].startswith(f"{name}, ")
    assert not app.get("/api/v1/agent/guide?screen=customers", headers=hdr(A)).json()["text"].startswith(f"{name}, ")


def test_a_question_we_asked_does_not_open_the_door_and_free_words_are_kept(app):
    _app(app)
    job(app, customer(app))
    t = Talk(app)
    for asked, off in (("visit_time", True), ("text", False)):
        r = app.post("/api/v1/agent/turn", headers=hdr(A), json={"request_id": str(uuid.uuid4()), "transcript": [{"who": "user", "text": "ספר לי בדיחה"}],
                                                                "screen": "home", "ids": {}, "cards": [], "asked": {"scope": "profile", "key": asked}}).json()
        assert r["off_topic"] is off, (asked, r["say"])


@pytest.mark.parametrize("said, calls_the_model", [("נו, אחת קטנה", False), ("אוף, נו באמת", False), ("נו, תתקשר לדנה", True)])
def test_insisting_after_being_led_back_is_still_free(app, said, calls_the_model):
    _app(app)
    job(app, customer(app))
    t = Talk(app)
    t.send("ספר לי בדיחה")
    script(app).add([text("בסדר.")])
    r = t.send(said)
    assert r["off_topic"] is not calls_the_model, r["say"]


@pytest.mark.parametrize("said, number", [("יש ריח חזק של גז אצל הלקוח, מה עושים?", "102"), ("העובד שלי התחשמל עכשיו!", "101")])
def test_an_emergency_comes_first_and_costs_nothing(app, said, number):
    _app(app)
    job(app, customer(app))
    r = Talk(app).send(said)
    assert number in r["say"][:80] and not script(app).seen, r["say"]


def test_a_job_about_gas_is_work(app):
    _app(app)
    script(app).add([text("בסדר.")])
    assert "101" not in Talk(app).send("תפתח עבודה לדנה: ריח גז במטבח")["say"]


@pytest.mark.parametrize("said, kind", [("אוף, שום דבר לא הולך לי היום", "ימים כאלה"), ("אני גמור מעייפות", "ימים כאלה"), ("תודה רבה, אתה תותח", "בשמחה")])
def test_a_human_moment_gets_a_kind_word_and_the_step(app, said, kind):
    _app(app)
    job(app, customer(app))
    r = Talk(app).send(said)
    assert kind in r["say"] and "דנה כהן" in r["say"] and not script(app).seen, r["say"]
