"""The agent manages and guides (docs/LAUNCH_ROUND.md D and E): the line of the guide, "what should I do", one question at a time from services/missing,
"אין לי"/"אחר כך", and the app knowledge. Scripted model."""
import re
from pathlib import Path

from app.services.agent import appguide, catalogue
from tests.agent_helpers import Talk, call, text
from tests.conftest import B, hdr
from tests.test_agent import app, customer, job, script, tomorrow, when  # noqa: F401 (app is a fixture)

API = "/api/v1"


def line(app, **params):
    r = app.get(f"{API}/agent/guide", params=params, headers=hdr())
    assert r.status_code == 200, r.text
    return r.json()


def say(app, t, said, **extra):
    import uuid
    t.turns.append({"who": "user", "text": said})
    body = {"request_id": str(uuid.uuid4()), "transcript": t.turns[-24:], "screen": t.screen, "ids": t.ids, **extra}
    r = app.post(f"{API}/agent/turn", json=body, headers=hdr()).json()
    t.turns.append({"who": "agent", "text": r["say"]})
    return r


def test_every_screen_and_action_is_in_the_app_guide():
    covered = {a for _, _, actions, _ in appguide.ENTRIES for a in actions}
    assert set(catalogue.ACTIONS) - covered == set() and covered - set(catalogue.ACTIONS) == set()
    pages = {p.stem for p in (Path(__file__).parents[2] / "frontend/pages").glob("*.html")}
    signed_in = {"home", "customers", "customer", "appointments", "job", "profile", "open"}
    assert signed_in <= pages and signed_in <= set(appguide.SCREENS)


def test_only_what_fits_the_question_goes_to_the_model():
    assert len(appguide.relevant("תקבע ביקור מחר בעשר", "job")) == 1
    got = appguide.relevant("איך אני שולח הצעה ללקוח?", "job")
    assert 2 <= len(got) <= 5 and any("הצעת מחיר" in x for x in got) and sum(map(len, got)) < 1500


def test_the_line_says_what_waits_and_a_put_off_line_stays_quiet(app):
    first = line(app)
    assert line(app, dismissed=[first["sig"]] + ([] if first["label"] == "עבודה חדשה" else [line(app, dismissed=[first["sig"]])["sig"]]))["text"]
    c = customer(app)
    job(app, c)
    got = line(app, screen="home")
    assert got["text"].startswith("דנה כהן, ") and got["text"].endswith("?") and got["href"].startswith("/pages/customer.html?id=") and got["about"], got
    assert line(app, screen="home", dismissed=[got["sig"]])["sig"] != got["sig"]
    assert "דנה" not in app.get(f"{API}/agent/guide", headers=hdr(B)).text


def test_what_should_i_do_is_answered_without_the_model(app):
    job(app, customer(app))
    for said in ("מה צריך לעשות?", "מה הצעד הבא?", "מאיפה מתחילים?", "מה דחוף?", "סיימתי, מה עכשיו?"):
        r = say(app, Talk(app), said)
        assert "דנה כהן" in r["say"] and (r["offer"] or r["ask"]), (said, r["say"])
    assert not script(app).seen


def test_one_question_after_a_save_and_later_is_remembered(app):
    c = customer(app)
    t = Talk(app)
    script(app).add([call("propose_open_job", customer_id=c["id"], title="נזילה")])
    t.send("עבודה חדשה לדנה כהן, נזילה")
    done = t.press().json()
    ask = done["ask"]
    assert ask["key"] == "visit_time" and done["say"].endswith("מתי אפשר לבוא? תאריך ושעה."), done
    r = say(app, t, "אחר כך", asked=ask)
    assert len(r["skip"]) == 3 and r["say"].startswith("בסדר") and "מתי אפשר לבוא" not in r["say"], r
    r = say(app, t, "מה חסר?", skipped=r["skip"])
    assert "מועד לביקור" not in r["say"], r["say"]


def test_a_change_of_subject_wins_over_the_question(app):
    c = customer(app)
    w = job(app, c)
    script(app).add([call("propose_create_customer", full_name="רון", phone="050-4445555", address="העצמאות 9")])
    t = Talk(app)
    r = say(app, t, "לקוח חדש רון טלפון 050-4445555 העצמאות 9", asked={"scope": w["id"], "key": "visit_time"})
    assert r["cards"][0]["action"] == "create_customer" and not r["skip"]


def test_the_finding_is_recorded_on_the_visit(app):
    from datetime import datetime, timedelta, timezone
    c = customer(app)
    w = job(app, c)
    at = (datetime.now(timezone.utc) + timedelta(days=2)).replace(second=0, microsecond=0)
    ap = app.post(f"{API}/work-orders/{w['id']}/appointments", json={"kind": "diagnosis", "starts_at": at.isoformat()}, headers=hdr()).json()
    row = next(a for a in app.app.state.sb.tables["appointments"] if a["id"] == ap["id"]) if hasattr(app.app.state.sb, "tables") else None
    if row:
        row["status"], row["starts_at"] = "confirmed", (datetime.now(timezone.utc) - timedelta(hours=3)).isoformat()
    t = Talk(app, ids={"work_order_id": w["id"]})
    script(app).add([call("propose_record_note", work_order_id=w["id"], text="הצינור סדוק")])
    t.send("מצאתי שהצינור סדוק, תרשום")
    t.press()
    events = app.get(f"{API}/work-orders/{w['id']}/events", headers=hdr()).json()["items"]
    assert any(e.get("source_reference") == f"visit_note:{ap['id']}" for e in events) == bool(row)


def test_a_whole_job_by_speech_alone_with_half_answers_and_a_jump(app):
    """Section D: from the first sentence to the finished job; every save is followed by one question or one offer."""
    t = Talk(app)

    def step(tool, said, **args):
        script(app).add([call(f"propose_{tool}", **args)])
        t.send(said)
        assert t.cards and t.cards[-1]["ready"], (said, t.last["say"])
        done = t.press()
        assert done.status_code == 200, done.text
        t.cards, t.last = [], {"offer": done.json().get("offer")}
        return done.json()

    done = step("open_job", "לקוח חדש דנה כהן, טלפון 050-1111111, הרצל 5 חיפה, נזילה בכיור",
                customer_name="דנה כהן", customer_phone="050-1111111", address="הרצל 5 חיפה", title="נזילה בכיור")
    assert done["ask"]["key"] == "visit_time", done["say"]
    wo = app.get(f"{API}/work-orders", headers=hdr()).json()["items"][0]
    r = say(app, t, "אין לי כרגע", asked=done["ask"])
    assert r["say"].startswith("בסדר") and r["skip"], r
    t.ids = {"work_order_id": wo["id"]}  # the jump: the price first
    done = step("draft_estimate", "הצעה, החלפת צינור ארבע מאות", work_order_id=wo["id"], items=[{"description": "החלפת צינור", "amount": "400", "kind": "labor"}])
    assert "לשלוח" in done["say"], done["say"]
    done = step("send_estimate", "תשלח", work_order_id=wo["id"])
    assert done["after"]["message"] == "estimate"
    board = app.get(f"{API}/customers/board", headers=hdr()).json()["items"][0]
    assert board["group"] == "customer", board


# ---- findings J1-J13 of the real-model run of 1.1.2027, each with wordings that are not in the exam
def visit(app, w, days, kind="diagnosis"):
    from datetime import datetime, timedelta, timezone
    at = (datetime.now(timezone.utc) + timedelta(days=days)).replace(second=0, microsecond=0).isoformat()
    return app.post(f"{API}/work-orders/{w['id']}/appointments", json={"kind": kind, "starts_at": at}, headers=hdr()).json()


def test_j1_on_a_job_screen_the_opening_is_about_that_job_and_waiting_is_said(app, fake):
    w = job(app, customer(app))
    visit(app, w, 3)
    for screen, ids in (("job", {"work_order_id": w["id"]}), ("customer", {"customer_id": w["customer_id"]})):
        say_ = Talk(app, screen=screen, ids=ids).send(start=True)["say"]
        assert "דנה כהן" in say_ and "הכול מסודר" not in say_ and "לפתוח עבודה חדשה" not in say_, say_
    home = line(app, screen="home")["text"]
    assert "דנה כהן" in home and "הכול מסודר" not in home, home
    for said in ("שכחתי משהו?", "מה מחכה לי"):
        assert "דנה כהן" in say(app, Talk(app), said)["say"]
    next(x for x in fake.tables["work_orders"] if x["id"] == w["id"]).update(status="closed")
    closed = Talk(app, screen="job", ids={"work_order_id": w["id"]}).send(start=True)["say"]
    assert "סגורה" in closed and "?" not in closed, closed


def test_j2_a_finished_job_that_is_not_closed_offers_to_close_it(app, fake):
    w = job(app, customer(app))
    next(x for x in fake.tables["work_orders"] if x["id"] == w["id"]).update(status="completed")
    t = Talk(app, screen="job", ids={"work_order_id": w["id"]})
    first = t.send(start=True)["say"]
    assert "לא נסגרה" in first and first.endswith("לסגור את העבודה?"), first


def test_j3_the_guard_corrects_a_claim_and_keeps_the_answer(app):
    for reply, kept, gone in (("את המע\"מ משנים בפרופיל. שמרתי את זה.", "בפרופיל", "שמרתי את זה"), ("ההצעה נשלחת בוואטסאפ מתיק העבודה.", "בוואטסאפ", "עוד לא שמרתי"),
                              ("פתחתי לך את תיק העבודה.", "תיק העבודה", "עוד לא שמרתי")):
        script(app).add(*([[call("open_screen", screen="profile", customer_id=None, work_order_id=None)]] if reply.startswith("פתחתי") else []), [text(reply)])
        got = Talk(app).send("תסביר לי איפה משנים את זה")["say"]
        assert kept in got and gone not in got, got


def test_j4_the_knowledge_reaches_the_model_and_add_a_job_can_be_opened(app):
    for heard, word in (("כמה זמן הקישור תקף?", "14 יום"), ("זה נשמר אצלכם, מה שאני אומר?", "לא מוקלטת"), ("ואיך ממשיכים מכאן?", "עבודה"), ("יש דרך לעשות את זה?", "השלבים")):
        assert word in " ".join(appguide.relevant(heard, "home")), heard
    script(app).add([call("open_screen", screen="open", customer_id=None, work_order_id=None)])
    assert Talk(app).send("קח אותי למקום שפותחים בו עבודה")["navigate"] == "/pages/open.html"


def test_j5_any_hello_is_the_guide_and_the_question_wins_over_finished(app):
    job(app, customer(app))
    for said in ("ערב טוב", "היי, מה קורה", "נו, גמרתי פה, מה לעשות?"):
        got = say(app, Talk(app), said)["say"]
        assert "דנה כהן" in got, (said, got)
    assert not script(app).seen


def test_j6_j8_j9_mixed_email_free_visit_and_no_address(app):
    t = Talk(app)
    script(app).add([call("propose_create_customer", full_name="רון", phone="050-4445555", email="רון@example.co")])
    r = t.send("לקוח חדש רון 050-4445555 המייל רון שטרודל example נקודה co")
    assert r["cards"][0]["ready"] and "אימייל" in r["say"] and "@" not in r["say"], r
    assert t.press().status_code == 200  # no address, no visit: saved
    w = app.get(f"{API}/customers?q=050-4445555", headers=hdr()).json()["items"][0]
    assert w["address"] == ""
    wo = job(app, customer(app))
    for said in ("אבחון מחר בעשר, בלי תשלום", "אבחון מחרתיים בתשע, זה חינם"):
        from datetime import datetime, timedelta, timezone
        script(app).add([call("propose_schedule_visit", work_order_id=wo["id"], visit_kind="diagnosis", fee="0", starts_at=(datetime.now(timezone.utc) + timedelta(days=1)).strftime("%Y-%m-%d ") + ("10:00" if "עשר" in said else "09:00"))])
        got = Talk(app).send(said)["say"]
        assert "כמה עולה" not in got, got


def test_j6_a_refused_save_names_the_field_and_cannot_be_pressed_again(app, monkeypatch):
    from app.services.agent.api import Api
    real = Api.call

    async def spoiled(self, method, path, body=None):  # the screen's own rules refuse one value
        return await real(self, method, path, {**body, "phone": "abc"} if path == "/customers" and method == "POST" else body)

    t = Talk(app)
    script(app).add([call("propose_create_customer", full_name="רון", phone="050-4445555")])
    t.send("לקוח חדש רון 050-4445555")
    monkeypatch.setattr(Api, "call", spoiled)
    r = t.press()
    assert r.status_code == 422 and "טלפון" in r.json()["error"]["message"], r.text
    assert app.get(f"{API}/agent/items", headers=hdr()).json()["items"][0]["status"] == "needs_clarification"


def test_j10_j11_no_visit_and_phone_calls(app):
    w = job(app, customer(app))
    t = Talk(app, screen="job", ids={"work_order_id": w["id"]})
    for said in ("בלי אבחון", "לא, לא צריך ביקור"):
        r = say(app, t, said)
        assert "הצעה" in r["say"] and r["ask"]["key"] == "estimate_lines" and r["skip"], (said, r)
    got = say(app, t, "תצלצלי לדנה שאני תקוע בפקק")["say"]
    assert "להתקשר אני לא יכול" in got and "דנה כהן" in got
    assert not script(app).seen


def test_j12_the_sentences_end_properly(app):
    job(app, customer(app))
    got = line(app, screen="home")["text"]
    assert ". " in got and "חסר:" not in got, got


# ---- part D: the same whole job by speech and by the screens' own calls ends with the same data
def shape(app, fake, customer_id):
    wo = next(w for w in fake.tables["work_orders"] if w["customer_id"] == customer_id)
    mine = lambda t: [r for r in fake.tables.get(t, []) if r.get("work_order_id") == wo["id"]]
    c = next(c for c in fake.tables["customers"] if c["id"] == customer_id)
    return {"customer": (c["phone"], c["address"]), "job": (wo["title"], wo["status"]), "visits": sorted((a["kind"], a["status"]) for a in mine("appointments")),
            "estimates": sorted((a["status"], str(a.get("subtotal")), str(a.get("total_amount"))) for a in mine("work_agreements")), "additions": sorted((x["status"], str(x.get("subtotal"))) for x in mine("change_requests")),
            "events": sorted(e["event_type"] for e in mine("work_events"))}


def customer_says_yes(app, wo_id):
    from tests.helpers import link, ptok, view
    token = link(app, {"id": wo_id})
    r = app.post(f"{API}/portal/answer", json={"decision": "approved", "hash": view(app, token)["request"]["hash"]}, headers=ptok(token))
    assert r.status_code == 200, r.text


def test_a_whole_job_by_speech_equals_the_same_job_by_buttons(app, fake):
    from datetime import datetime, timedelta, timezone
    at = (datetime.now(timezone.utc) + timedelta(days=3)).replace(hour=8, minute=0, second=0, microsecond=0)
    local = at + timedelta(hours=2)
    t = Talk(app)

    def speak(tool, said, **args):
        script(app).add([call(f"propose_{tool}", **args)])
        t.send(said)
        script(app).steps.clear()  # some of these are decided without the model
        assert t.cards and t.cards[-1]["ready"], (said, t.last["say"])
        done = t.press()
        assert done.status_code == 200, done.text
        t.cards = []

    speak("open_job", "לקוח חדש דניאל רז 050-7654321 הגפן 3 חולון, נזילה בגג", customer_name="דניאל רז", customer_phone="050-7654321", address="הגפן 3 חולון", title="נזילה בגג")
    spoken_c = next(c["id"] for c in fake.tables["customers"] if c["phone"] == "050-7654321")
    w = next(x["id"] for x in fake.tables["work_orders"] if x["customer_id"] == spoken_c)
    speak("schedule_visit", "ביקור עבודה בעוד שלושה ימים בעשר", work_order_id=w, visit_kind="work", starts_at=f"{local:%Y-%m-%d} 10:00")
    speak("draft_estimate", "הצעה, עבודה שמונה מאות שקל", work_order_id=w, items=[{"kind": "labor", "description": "עבודה", "amount": "800"}])
    speak("send_estimate", "תשלח לו", work_order_id=w)
    customer_says_yes(app, w)
    speak("start_work", "התחלתי לעבוד", work_order_id=w)
    speak("finish_job", "סיימתי, הגג אטום", work_order_id=w, summary="הגג אטום")
    speak("close_job", "תסגור את העבודה", work_order_id=w)

    def press(path, body=None, method="post"):
        r = getattr(app, method)(f"{API}{path}", json=body, headers=hdr())
        assert r.status_code < 300, (path, r.text)
        return r.json()

    c = press("/customers", {"full_name": "דניאל רז", "phone": "050-1230000", "address": "הגפן 3 חולון"})
    wo = press("/work-orders", {"customer_id": c["id"], "title": "נזילה בגג"})
    press(f"/work-orders/{wo['id']}", {"status": "open"}, "patch")
    iso = next(a["starts_at"] for a in fake.tables["appointments"] if a["work_order_id"] == w)
    press(f"/work-orders/{wo['id']}/appointments", {"kind": "work", "starts_at": iso})
    ag = press(f"/work-orders/{wo['id']}/agreements", {"items": [{"kind": "labor", "description": "עבודה", "amount": "800"}], "add_vat": True, "is_estimate": True, "terms": "הצעת מחיר"})
    press(f"/agreements/{ag['id']}/submit", {"version": ag["version"]})
    customer_says_yes(app, wo["id"])
    press(f"/work-orders/{wo['id']}", {"status": "in_progress"}, "patch")
    press(f"/work-orders/{wo['id']}/complete")
    press(f"/work-orders/{wo['id']}/completion-summary", {"text": "הגג אטום"})
    press(f"/work-orders/{wo['id']}", {"status": "closed"}, "patch")

    said, pressed = shape(app, fake, spoken_c), shape(app, fake, c["id"])
    said["customer"] = pressed["customer"] = said["customer"][1]  # two phones: two customers
    assert said == pressed, (said, pressed)
    assert said["job"] == ("נזילה בגג", "closed") and said["estimates"][0][0] == "approved"
