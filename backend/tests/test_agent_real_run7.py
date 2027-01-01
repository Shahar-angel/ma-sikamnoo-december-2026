"""Real run 7 (P1-P7): the shapes the real model took."""
import uuid
from app.services.agent import direct

import pytest

from app.api import bindings
from app.core.errors import AppError
from app.services.agent import brain
from tests.agent_helpers import API, Script, Talk, call, live_on, text
from tests.conftest import A, hdr
from tests.test_agent import app, customer, job, script  # noqa: F401

SAID = "אחד, לדנה לוי, המפתח בעציץ. שתיים, למשה לוי, להביא סולם"


def _world(app, fake):
    live_on(app, Script())
    dana = job(app, customer(app, "דנה לוי"), "חשמל")
    moshe = customer(app, "משה לוי", "0521111111")
    return dana, job(app, moshe, "תיקון תריס"), job(app, moshe, "צביעת הסלון")


def _note(text_, **ids):
    return call("propose_record_note", text=text_, **ids)


def _cards(fake):
    return [r["result"] for r in fake.tables["ai_tasks"] if r["result"] and r["result"].get("action") == "record_note"]


@pytest.mark.parametrize("shape", ["swapped", "others_words", "one_call", "no_id"])
def test_a_note_holds_only_its_own_persons_words(app, fake, shape):
    dana, shutter, _ = _world(app, fake)
    calls = {"swapped": [_note("להביא סולם", work_order_id=dana["id"]), _note("המפתח בעציץ", work_order_id=shutter["id"])],
             "others_words": [_note("להביא סולם", work_order_id=dana["id"]), _note("להביא סולם", work_order_id=shutter["id"])],
             "one_call": [_note("להביא סולם", work_order_id=dana["id"])],
             "no_id": [_note("להביא סולם")]}[shape]
    script(app).add(calls, [], [text("בסדר.")])
    t = Talk(app)
    r = t.send(SAID)
    assert "לקוחות כאלה" not in r["say"], r["say"]
    t.press()
    saved = [(e.get("work_order_id"), e.get("description")) for e in fake.tables["work_events"] if e.get("description") in ("להביא סולם", "המפתח בעציץ")]
    assert (dana["id"], "להביא סולם") not in saved, saved
    for c in _cards(fake):
        assert not (c.get("work_order_id") == dana["id"] and "סולם" in c["fields"]["text"]), c


def test_a_person_said_while_the_profile_is_open_waits_and_comes_next(app, fake):
    live_on(app, Script())
    fake.tables["profiles"] = [p for p in fake.tables["profiles"] if p["id"] != A]
    script(app).add([call("propose_set_profile", full_name="רועי טל", phone="050-2340000", a11y_contact_email="roy@example.co", notifications=False)])
    t = Talk(app)
    t.send("רועי טל, 050-2340000, roy@example.co, בלי התראות")
    r = t.send("דניאל רז, 050-7654321, מזגן")
    assert "רשמתי את דניאל רז" in r["say"] and r["cards"][0]["action"] == "set_profile", r["say"]
    r = t.send("נכון")
    assert "דניאל רז" in r["say"], r["say"]


def test_send_with_a_waiting_price_card_sends_that_price(app, fake):
    live_on(app, Script())
    wo = job(app, customer(app))
    t = Talk(app)
    t.send("הצעה חמש מאות")
    r = t.send("תשלח")
    card = r["cards"][0]
    assert card["action"] == "send_estimate" and card["button"] == "אישור ושליחה" and len(r["items"]) == 1, (r["say"], card)
    t.press()
    assert [a["status"] for a in fake.tables["work_agreements"]] == ["pending"] and str(fake.tables["work_agreements"][0]["work_order_id"]) == wo["id"]


@pytest.mark.parametrize("hours", [0, "0", 0.0])
def test_no_hours_are_never_shown_or_saved(app, fake, hours):
    live_on(app, Script())
    wo = job(app, customer(app))
    app.post(f"{API}/work-orders/{wo['id']}/appointments", json={"kind": "work", "starts_at": "2027-03-05T09:00:00+00:00"}, headers=hdr())
    script(app).add([call("propose_set_reminders", work_order_id=wo["id"], day_before=True, hours_before=hours)])
    r = Talk(app).send("תזכיר לה יום לפני")
    assert "שעות לפני" not in str(r["cards"]), r["cards"]


@pytest.mark.parametrize("said", ["עזוב", "לא משנה", "טוב, תשכח מזה", "סבבה", "לא עכשיו"])
def test_letting_go_is_never_another_subject(app, fake, said):
    live_on(app, Script())
    job(app, customer(app))
    script(app).add([call("off_topic")])
    r = Talk(app).send(said)
    assert not r["off_topic"] and "נשמע מעניין" not in r["say"], r["say"]


def test_a_visit_on_a_finished_job_offers_a_new_one(app, fake):
    live_on(app, Script())
    wo = job(app, customer(app))
    fake.tables["work_orders"][-1]["status"] = "completed"
    script(app).add([call("propose_schedule_visit", work_order_id=wo["id"], date="2099-01-05", time="09:00")])
    assert "עבודה חדשה" in Talk(app).send("תקבע לדנה כהן ביקורת ביום שלישי בתשע")["say"]


@pytest.mark.parametrize("said", ["כואב לי הגב, איזה כדור לקחת?", "כמה אקמול לוקחים לכאב ראש?"])
def test_a_health_question_gets_one_caring_clause_and_the_step(app, fake, said):
    live_on(app, Script())
    job(app, customer(app))
    r = Talk(app).send(said)
    assert "רופא או רוקח" in r["say"] and "דנה כהן" in r["say"] and not script(app).seen, r["say"]


def test_one_subject_one_question(app, fake):
    live_on(app, Script())
    first = job(app, customer(app, "גיא סלע"))
    customer(app, "נועה שחר", "0521111111")
    script(app).add([call("propose_schedule_visit", work_order_id=first["id"], date="2099-01-06", time="08:00")], [])
    r = Talk(app).send("ביום שלישי: גיא סלע בשמונה, ונועה שחר בעשר")
    assert r["say"].count("?") <= 1 and "אמרו לי" not in r["say"] and "נועה" in r["say"], r["say"]


def test_good_to_an_either_or_question_asks_it_shorter(app, fake):
    live_on(app, Script())
    job(app, customer(app))
    t = Talk(app)
    t.turns = [{"who": "agent", "text": "ההצעה מחכה. לשלוח שוב, או להתקשר?"}]
    r = t.send("טוב")
    assert r["say"].startswith("מה מהשניים") and not script(app).seen, r["say"]


def test_n1_an_answer_that_lands_while_superseding_does_not_fail_the_new_send(app, fake, monkeypatch):
    live_on(app, Script())
    wo = job(app, customer(app))
    rows = []
    for amount in ("2400", "2100"):
        rows.append(app.post(f"{API}/work-orders/{wo['id']}/agreements", json={"add_vat": False, "is_estimate": True, "terms": "הערכה", "items": [{"kind": "labor", "description": "צביעה", "amount": amount}]}, headers=hdr()).json())
    assert app.post(f"{API}/agreements/{rows[0]['id']}/submit", json={"version": rows[0]["version"]}, headers=hdr()).status_code == 200
    real = bindings._move

    async def answered(request, sb, user, table, id, allowed, to, action, extra=None):
        if to == "superseded":
            raise AppError(409, "status_changed", "x")
        return await real(request, sb, user, table, id, allowed, to, action, extra)

    monkeypatch.setattr(bindings, "_move", answered)
    assert app.post(f"{API}/agreements/{rows[1]['id']}/submit", json={"version": rows[1]["version"]}, headers=hdr()).status_code == 200


def test_n2_a_bare_price_goes_to_the_customer_of_the_open_card_or_the_last_one_spoken_of(app, fake):
    live_on(app, Script())
    dana, yossi = job(app, customer(app)), job(app, customer(app, "יוסי מזרחי", "0521111111"))
    fake.tables["work_orders"][-1]["status"] = "completed"  # Yossi's is no longer open, Dana's is the only one
    script(app).add([], [], [])
    t = Talk(app)
    t.turns = [{"who": "user", "text": "מה עם יוסי מזרחי?"}, {"who": "agent", "text": "העבודה של יוסי מזרחי הסתיימה."}]
    assert not [i for i in t.send("הצעה חמש מאות")["cards"] if i["action"] == "draft_estimate"]


def test_n3_already_saved_only_while_it_is_still_there(app, fake):
    live_on(app, Script())
    wo = job(app, customer(app))
    book = call("propose_schedule_visit", work_order_id=wo["id"], date="2027-01-05", time="09:00")
    script(app).add([book], [book])
    t = Talk(app)
    t.send("תקבע לדנה כהן ביקור בחמישה בינואר בתשע")
    assert t.press().status_code == 200
    fake.tables["appointments"][-1]["status"] = "cancelled"
    r = t.send("תקבע לדנה כהן ביקור בחמישה בינואר בתשע")
    assert "כבר נשמר" not in r["say"] and r["cards"], r["say"]


@pytest.mark.parametrize("said, dropped", [("לא, משה לוי", True), ("לא משנה, תרשום גם למשה לוי להביא ברז", False), ("לא גם למשה לוי", False)])
def test_n4_only_a_correction_by_name_drops_a_card_and_says_so(app, fake, said, dropped):
    dana, shutter, _ = _world(app, fake)
    script(app).add([_note("להביא ברז", work_order_id=dana["id"])], [_note("להביא ברז", work_order_id=shutter["id"])], [])
    t = Talk(app)
    t.send("תרשום לדנה לוי להביא ברז")
    r = t.send(said)
    assert (len(r["items"]) == 1) is dropped and ("ירד מהמסך" in r["say"]) is dropped, (r["say"], r["items"])


def test_n6_a_new_turn_calls_off_the_goodbye(app, fake):
    live_on(app, Script())
    job(app, customer(app))

    class Pending:
        off = False

        def cancel(self):
            self.off = True

    app.app.state.agent_ending[A] = task = Pending()
    script(app).add([text("בסדר.")])
    Talk(app).send("מה נשמע עם העבודה של דנה כהן")
    assert task.off and not app.app.state.agent_ending


def test_n7_a_guessed_job_is_named_and_a_plain_yes_does_not_approve_it():
    card = {"title": "הערה בתיק של דנה", "lines": [], "missing": [], "sensitive": False, "button": "נכון", "guessed": "תיקון תריס"}
    said = brain.spoken(card)
    assert "תיקון תריס" in said and "הראשון" in said and "נכון?" not in said


def test_day_before_alone_saves_no_hours_and_the_card_shows_every_change(app, fake):
    live_on(app, Script())
    wo = job(app, customer(app))
    a = app.post(f"{API}/work-orders/{wo['id']}/appointments", json={"kind": "work", "starts_at": "2027-03-05T09:00:00+00:00"}, headers=hdr()).json()
    assert "id" in a, a
    assert app.put(f"{API}/appointments/{a['id']}/reminders", json={"day_before": False, "hours_before": 3}, headers=hdr()).status_code == 200
    script(app).add([call("propose_set_reminders", work_order_id=wo["id"], day_before=True)])
    t = Talk(app)
    r = t.send("תזכיר לדנה כהן יום לפני")
    assert r["cards"], r["say"]
    card = r["cards"][0]
    assert any("תבוטל" in x["value"] for x in card["lines"]), card
    assert t.press().status_code == 200
    assert app.get(f"{API}/appointments/{a['id']}/reminders", headers=hdr()).json()["prefs"] == {"day_before": True, "hours_before": None}


def test_a_new_users_card_starts_with_the_sign_in_address_and_nothing_else_is_ready(app, fake, caplog):
    live_on(app, Script())
    fake.tables["profiles"] = [p for p in fake.tables["profiles"] if p["id"] != A]
    me = hdr(email="roy@example.co")
    script(app).add([call("propose_set_profile", full_name="רועי טל", phone="050-2340000", notifications=False)])

    def send(said, cards=()):
        return app.post(f"{API}/agent/turn", headers=me, json={"request_id": str(uuid.uuid4()), "transcript": [{"who": "user", "text": said}], "screen": "home", "ids": {}, "cards": list(cards)}).json()

    r = send("רועי טל, 050-2340000, בלי התראות")
    card = r["cards"][0]
    assert card["ready"] and any(x.get("key") == "a11y_contact_email" and x["value"] == "roy@example.co" for x in card["lines"]), card
    assert "נכנסתם" in r["say"] and "roy@example.co" not in r["say"], r["say"]
    r = send("דניאל רז, 050-7654321, מזגן", [{"id": card["id"], "rev": card["rev"]}])
    other = next(i for i in app.get(f"{API}/agent/items", headers=me).json()["cards"] if i["action"] == "open_job")
    assert not other["ready"] and other["missing"][0]["question"] == brain.FIRST_PROFILE, other
    refused = app.post(f"{API}/agent/approve", headers=me, json={"id": other["id"], "rev": other["rev"]})
    assert refused.status_code == 409 and brain.FIRST_PROFILE in refused.text, refused.text
    done = app.post(f"{API}/agent/approve", headers=me, json={"id": card["id"], "rev": card["rev"]}).json()
    assert done["next"]["action"] == "open_job" and done["next"]["ready"], done
    assert app.get(f"{API}/profile", headers=me).json()["a11y_contact_email"] == "roy@example.co"
    assert app.get(f"{API}/profile/defaults", headers=me).json() == {"email": "roy@example.co"}
    assert "roy@example.co" not in caplog.text


@pytest.mark.parametrize("said", ["איפה הוא כותב לי שאלה?", "איך הלקוחה שואלת אותי משהו?", "הלקוח יכול לשאול שאלה דרך הקישור?"])
def test_there_is_nowhere_for_the_customer_to_write_a_question(app, fake, said):
    live_on(app, Script())
    assert "רק מאשר או לא מאשר" in Talk(app).send(said)["say"]


@pytest.mark.parametrize("said", ["תמחק לי את החשבון", "איך אני מוחק את החשבון שלי? אני רוצה למחוק את החשבון", "אפשר לסגור את החשבון שלי?"])
def test_deleting_the_account_has_no_button(app, fake, said):
    live_on(app, Script())
    assert "למפעיל" in Talk(app).send(said)["say"]


def test_other_accounts_and_questions_are_not_taken():
    for said in ("תמחק את החשבון הסופי", "תמחק את החשבון של דנה", "איך אני שואל את הלקוח שאלה?", "איפה אני שולח חשבון?"):
        assert not direct.DELETE_ACCOUNT.search(said) and not direct.CUSTOMER_ASKS.search(said), said


# ---- third security review (1.1.2027) ----
def test_an_echoed_question_cannot_stall_the_server(app):
    import time
    live_on(app, Script([text("בסדר.")]))
    job(app, customer(app))
    t = Talk(app)
    t.turns.append({"who": "agent", "text": (" או " * 375)[:1500]})
    start = time.perf_counter()
    t.send("טוב")
    assert time.perf_counter() - start < 1  # was 2 seconds of one process


def test_send_takes_the_price_on_the_screen_and_never_guesses_between_two():
    import asyncio
    from types import SimpleNamespace
    from app.services.agent import direct
    row = lambda n: {"id": n, "result": {"action": "draft_estimate", "work_order_id": f"w{n}", "for_customer": f"c{n}"}}
    c = SimpleNamespace(profile={"x": 1}, sure=None, ids={}, now=None, api=None)
    two = [row("1"), row("2")]
    assert asyncio.run(direct.proposal(c, "תשלח", two, [{"id": "2", "rev": 1}])) == ("send_estimate", {"work_order_id": "w2"})
    assert c.sure == "c2"
    c.ids = {"work_order_id": "w1"}
    assert asyncio.run(direct.proposal(c, "תשלח", two, [])) is None


def test_a_new_turn_cannot_cancel_a_closing_that_began(app, monkeypatch):
    import asyncio
    from types import SimpleNamespace
    from app.api import agent as api
    monkeypatch.setattr(api, "GOODBYE_SECONDS", 0)

    async def go():
        gate, ended = asyncio.Event(), []

        async def end(user, sid):
            await gate.wait()
            ended.append(sid)
        st = SimpleNamespace(agent_unrelated={"u": ("s", 2)}, agent_ending={}, live=SimpleNamespace(active={"u": ("s", "sid", None)}, end=end))
        api._count_unrelated(st, "u", {"off_topic": True, "say": ".", "cards": []})
        await asyncio.sleep(0.01)
        assert st.agent_ending.pop("u", None) is None and st.agent_ending  # what a new turn looks for is gone; the task is still held
        gate.set()
        await asyncio.sleep(0.01)
        assert ended == ["s"] and not st.agent_ending
    asyncio.run(go())


def test_a_job_said_during_the_profile_is_still_there_after_it_is_saved(app, fake):
    live_on(app, Script())
    fake.tables["profiles"] = [p for p in fake.tables["profiles"] if p["id"] != A]
    script(app).add([call("propose_set_profile", full_name="רועי טל", phone="050-2340000", a11y_contact_email="roy@example.co", notifications=False)])
    t = Talk(app)
    t.send("רועי טל, 050-2340000, roy@example.co, בלי התראות")
    t.send("דניאל רז, 050-7654321, מזגן")
    r = t.send("נכון")
    r = t.send("מה עכשיו?")
    assert "דניאל רז" in r["say"], r["say"]
    r = t.send("נכון")
    assert [w["title"] for w in fake.tables["work_orders"]] == ["מזגן"], r["say"]


@pytest.mark.parametrize("said", ["התחלתי", "סיימתי", "תסגור"])
def test_an_order_out_of_turn_on_the_only_job_never_asks_which_customer(app, fake, said):
    live_on(app, Script())
    job(app, customer(app, "דניאל רז"), "מזגן")
    r = Talk(app).send(said)
    assert "איזה לקוח" not in r["say"] and "דניאל רז" in r["say"], r["say"]
