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
