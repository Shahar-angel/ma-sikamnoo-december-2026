"""REAL_RUN_5, L1-L12: what is now decided in code, in words that are not in the exam."""
import re
from datetime import datetime

from app.agents import hebrew as H
from app.core.config import Settings
from app.services import portal
from app.services.agent import appguide, catalogue as C, direct
from tests.test_agent import app  # noqa: F401  (fixture)


def test_every_number_the_app_guide_says_comes_from_the_code():
    allowed = {Settings.portal_token_days, portal.AFTER_DONE_DAYS, portal.APP_DAYS, portal.MAX_LIVE_LINKS}
    assert {int(n) for _, _, _, text in appguide.ENTRIES for n in re.findall(r"[0-9]+", text)} <= allowed
    assert f"{Settings.portal_token_days} יום מהשליחה" in appguide.LINK_LIFE and f"{portal.AFTER_DONE_DAYS} יום" in appguide.LINK_LIFE


def test_link_lifetime_and_vat_place_are_asked_in_other_words():
    for said in ("עד מתי הלינק ששלחתי בתוקף?", "הקישור של דנה עדיין פעיל?"):
        assert direct.LINK_ASKED.search(said), said
    assert not direct.LINK_ASKED.search("שהקישור שלה יפסיק לעבוד")
    for said in ("איך משנים את המע\"מ?", "איפה מגדירים אם יש מעמ?"):
        assert direct.VAT_WHERE.search(said), said


def test_one_price_and_nothing_else():
    assert direct.one_price("הצעת מחיר שלוש מאות ועוד מע\"מ") == {"add_vat": True}
    assert direct.one_price("תכין הצעה של אלף ומאתיים שקל") == {}
    for said in ("הצעה חמש מאות על החלפת ברז", "הצעה חמש מאות ועוד מאה על חלקים", "ההצעה נשלחה?"):
        assert direct.one_price(said) is None, said


def test_a_name_and_a_phone_are_a_new_person():
    assert direct.new_person("יעל בר, 052-1112233, דוד שמש") == {"customer_name": "יעל בר", "customer_phone": "052-1112233", "title": "דוד שמש"}
    assert direct.new_person("אורי בן דוד, אפס חמש ארבע אחת שתיים שלוש ארבע חמש שש שבע")["customer_name"] == "אורי בן דוד"
    for said in ("הטלפון שלו, 052-1112233", "תעדכן את דנה, 052-1112233", "יעל בר, מחר בעשר"):
        assert direct.new_person(said) is None, said


def test_a_phone_said_in_pairs_and_hundreds():
    for said, want in (("אפס חמישים וארבע שבע מאות ארבעים ושלוש חמש מאות ושבע", None), ("אפס חמישים ושמונה ארבע מאות שלושים ושש תשעים ואחת", "058-4003691"),
                       ("אפס חמישים וארבע מאתיים ושלושים ארבעים ואחת", None), ("אפס חמישים מאה עשרים ושלוש ארבעים וחמש", "050-1002345"),
                       ("אפס שלוש שש מאות עשרים ושתיים ארבעים וחמש", None)):
        got = H.phone_from_speech(H.tokens(said))
        assert want is None or got == want, (said, got)
    assert H.phone_from_speech(H.tokens("אפס חמישים ושתיים שלוש מאות עשרים ואחת חמישים וארבע")) == "052-3002154"
    assert H.phone_from_speech(H.tokens("אפס חמישים ושלוש שתים עשרה שלושים וארבע חמישים ושש")) == "053-1234" + "56"


def test_house_numbers_are_written_as_digits_and_street_names_stay():
    assert C.house_digits("הרצל שתים עשרה, חולון") == "הרצל 12, חולון"
    assert C.house_digits("הגפן עשרים ושלוש") == "הגפן 23"
    for street in ("ששת הימים 4", "אחד העם 7", "שדרות שבעת הכוכבים"):
        assert C.house_digits(street) == street


def test_the_day_before_reminder_follows_the_senders_rule():
    at = lambda t: H.to_local(C.day_before_at(H.from_local(datetime.fromisoformat(t)).isoformat())).strftime("%d %H:%M")
    assert [at("2027-01-05T10:00"), at("2027-01-05T06:00"), at("2027-01-05T22:00")] == ["04 10:00", "03 20:00", "04 20:00"]


def test_late_and_short_orders():
    for said in ("אני קצת באיחור", "תגיד שאני מתעכב"):
        assert direct.LATE.search(said), said
    assert direct.PURE_TIME.match("רבע שעה") and direct.PURE_TIME.match("עשרים דקות") and not direct.PURE_TIME.match("מחר בעשר")
    assert direct.SEND.match("טוב תשלח לה") and direct.CLOSE.match("תסגור את העבודה") and not direct.CLOSE.match("סגור איתו על מחר")


# ---- whole turns, with a model that says nothing
def _app(app):
    from tests.agent_helpers import Script, live_on
    return live_on(app, Script())


def test_one_price_a_short_order_and_the_agreed_sum_without_the_model(app, fake):
    from tests.agent_helpers import Talk
    from tests.test_agent import customer, job, script
    _app(app)
    w = job(app, customer(app))
    t = Talk(app, ids={"work_order_id": w["id"]})
    t.send("הצעת מחיר שלוש מאות ועוד מע\"מ")
    assert t.cards[0]["ready"] and not script(app).seen, t.last["say"]
    assert t.press().status_code == 200
    t.cards = []
    say = t.send("מה כתוב בהצעה?")["say"]
    assert "354.00" in say and "המחיר על המסך" not in say and not script(app).seen, say
    assert "יום מהשליחה" in t.send("כמה זמן הלינק בתוקף?")["say"]
    assert t.send("איפה משנים את המע\"מ?")["navigate"] == "/pages/profile.html"


def test_the_same_note_again_a_moment_after_it_was_saved_is_not_a_second_card(app, fake):
    from tests.agent_helpers import Talk, call
    from tests.test_agent import customer, job, script
    _app(app)
    w = job(app, customer(app))
    t = Talk(app, ids={"work_order_id": w["id"]})
    for said in ("תרשום שצריך להביא סולם", "כן וגם את זה"):
        script(app).add([call("propose_record_note", work_order_id=w["id"], text="להביא סולם")])
        t.send(said)
        if t.cards:
            assert t.press().status_code == 200
            t.cards = []
    assert "כבר נשמר" in t.last["say"], t.last["say"]


def test_a_new_person_then_short_words_stay_on_the_job_just_opened(app, fake):
    from tests.agent_helpers import Talk
    from tests.test_agent import customer, job, script
    _app(app)
    job(app, customer(app))  # another open job: "the only one" is not enough
    t = Talk(app)
    t.send("יעל בר, 052-1112233, דוד שמש")
    assert t.cards[0]["ready"], t.last["say"]
    assert t.press().status_code == 200
    t.cards = []
    t.send("הצעת מחיר אלף ומאתיים")
    assert t.cards and t.cards[0]["ready"] and "יעל בר" in t.cards[0]["title"] and not script(app).seen, t.last["say"]


def test_being_late_is_the_next_visit_and_the_time_follows(app, fake):
    from datetime import timedelta, timezone
    from tests.agent_helpers import Talk
    from tests.test_agent import customer, job, script
    from tests.conftest import hdr
    _app(app)
    w = job(app, customer(app))
    at = (datetime.now(timezone.utc) + timedelta(hours=20)).replace(second=0, microsecond=0).isoformat()
    assert app.post(f"/api/v1/work-orders/{w['id']}/appointments", json={"kind": "work", "starts_at": at}, headers=hdr()).status_code == 201
    t = Talk(app)
    t.send("אני קצת באיחור")
    assert t.cards and not t.cards[0]["ready"], t.last["say"]
    t.send("רבע שעה")
    assert t.cards[0]["ready"] and not script(app).seen, t.last["say"]


def test_an_optional_detail_is_asked_once_and_never_instead_of_the_next_step(app, fake):
    from tests.agent_helpers import Talk
    _app(app)
    t = Talk(app)
    first, again = t.send("מה עכשיו?")["say"], t.send("מה קודם?")["say"]
    assert "העסק" not in again and "לפתוח עבודה חדשה" in again, (first, again)


def test_late_said_just_after_the_hour_is_that_visit(app, fake):
    from datetime import timedelta, timezone
    from tests.agent_helpers import Talk
    from tests.test_agent import customer, job
    from tests.conftest import hdr
    _app(app)
    cust = customer(app)
    jobs = [job(app, cust), job(app, cust)]
    now = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    ids = [app.post(f"/api/v1/work-orders/{w['id']}/appointments", json={"kind": "work", "starts_at": (now + timedelta(hours=h)).isoformat()}, headers=hdr()).json()["id"] for w, h in zip(jobs, (3, 20))]
    next(a for a in fake.tables["appointments"] if a["id"] == ids[0])["starts_at"] = (now - timedelta(minutes=5)).isoformat()
    t = Talk(app)
    t.send("אני מאחר")
    assert not t.cards and "כבר עברה" in t.last["say"] and f"id={cust['id']}" in t.last["navigate"], t.last
