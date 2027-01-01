"""The agent leads (services/agent/lead): opening about a customer, "כן" to the offered step, "מה עכשיו?", an edit of a sent addition, sending again.
Scripted model; the next step itself is services/nextstep (test_board.py)."""
import uuid

from tests.agent_helpers import Talk, call, text
from tests.conftest import A, B, hdr
from tests.test_agent import app, customer, job, script, tomorrow  # noqa: F401 (app is a fixture)

API = "/api/v1"


def about(app, c, who=A):
    t = Talk(app, who=who)
    body = {"request_id": str(uuid.uuid4()), "transcript": [], "screen": "customers", "ids": {"customer_id": c["id"]}, "start": True, "subject": True}
    t.last = app.post(f"{API}/agent/turn", json=body, headers=hdr(who)).json()
    t.turns.append({"who": "agent", "text": t.last["say"]})
    return t


def yes(app, t, offer, said="כן"):
    t.turns.append({"who": "user", "text": said})
    body = {"request_id": str(uuid.uuid4()), "transcript": t.turns, "screen": "customers", "cards": [{"id": x["id"], "rev": x["rev"]} for x in t.cards], "offer": offer}
    r = app.post(f"{API}/agent/turn", json=body, headers=hdr(t.who)).json()
    t.cards = r["cards"]
    t.turns.append({"who": "agent", "text": r["say"]})
    return r


def estimate(app, w, amount="500.00"):
    r = app.post(f"{API}/work-orders/{w['id']}/agreements", json={"items": [{"kind": "labor", "description": "עבודה", "amount": amount}], "add_vat": False, "is_estimate": True, "terms": "t"}, headers=hdr())
    assert r.status_code == 201, r.text
    return r.json()


def addition(app, w, what="ברז", amount="200.00", send=True):
    ch = app.post(f"{API}/work-orders/{w['id']}/changes", json={"description": what, "items": [{"kind": "part", "description": what, "amount": amount}], "add_vat": False}, headers=hdr()).json()
    return app.post(f"{API}/changes/{ch['id']}/submit", json={"version": ch["version"]}, headers=hdr()).json() if send else ch


def got(app, w, what):
    return app.get(f"{API}/work-orders/{w['id']}/{what}", headers=hdr()).json()["items"]


def test_opening_says_the_line_of_the_card_and_yes_prepares_its_step(app):
    c = customer(app)
    w = job(app, c)
    estimate(app, w)
    board = app.get(f"{API}/customers/board", headers=hdr()).json()["items"][0]
    t = about(app, c)
    assert t.last["say"].startswith("דנה כהן, ") and (board.get("fact") or board)["line"] in t.last["say"] and t.last["say"].endswith("?"), t.last["say"]
    assert t.last["offer"] == c["id"] and not t.last["cards"]
    r = yes(app, t, t.last["offer"])
    assert r["cards"][0]["sensitive"] and r["cards"][0]["ready"] and not script(app).seen, r["say"]  # no model call
    yes(app, t, None, "נכון")  # a voice "yes" never sends
    assert got(app, w, "agreements")[0]["status"] == "draft"


def test_yes_without_an_offer_is_not_a_step(app):
    c = customer(app)
    job(app, c)
    t = about(app, c)
    script(app).add([text("במה לעזור?")])
    assert not yes(app, t, None)["cards"]


def test_another_owners_ids_open_nothing(app):
    theirs = customer(app, "רון סודי", who=B)
    t = about(app, theirs)
    assert "רון" not in t.last["say"] and t.last["offer"] is None and not t.last["cards"], t.last["say"]
    assert "רון" not in yes(app, t, theirs["id"])["say"]


def test_what_now_counts_and_offers_the_first_only(app):
    for i, name in enumerate(("אבי אור", "בני בר", "גדי גל", "דוד דן")):
        job(app, customer(app, name, f"050-111111{i}"))
    t = Talk(app)
    r = t.send("מה עכשיו?")
    assert r["say"].startswith("4 דברים מחכים") and sum(n in r["say"].split(" נתחיל")[0] for n in ("אבי", "בני", "גדי", "דוד")) == 3, r["say"]
    assert r["offer"] and r["navigate"] == "/pages/customers.html" and not script(app).seen
    assert t.send("מה שכחתי?")["say"] == "לא שכחתם כלום."


def test_one_breath_about_a_visit_goes_to_three_places(app):
    c = customer(app)
    w = job(app, c)
    script(app).add([call("propose_record_note", work_order_id=w["id"], text="הצינור סדוק"),
                     call("propose_draft_estimate", work_order_id=w["id"], items=[{"description": "החלפת צינור", "amount": "400", "kind": "labor"}]),
                     call("propose_schedule_visit", work_order_id=w["id"], visit_kind="work", date=tomorrow().split("T")[0], time="10:00")])
    r = Talk(app, ids={"work_order_id": w["id"]}).send("הייתי אצלה, הצינור סדוק, צריך להחליף, ארבע מאות, אני חוזר מחר בעשר")
    assert len(r["items"]) == 3 and len(r["cards"]) == 1, r["say"]


def test_a_sent_addition_is_changed_by_a_press_only(app):
    c = customer(app)
    w = job(app, c)
    addition(app, w)
    t = Talk(app, ids={"work_order_id": w["id"]})
    script(app).add([call("propose_update_change", work_order_id=w["id"], items=[{"description": "ברז", "amount": "250", "kind": "part"}])])
    card = t.send("תשנה את התוספת של הברז למאתיים חמישים")["cards"][0]
    assert card["sensitive"] and card["ready"], card
    t.send("נכון")
    assert got(app, w, "changes")[0]["additional_amount"] == "200.00"
    r = t.press(card)
    assert r.status_code == 200 and r.json()["after"]["message"] == "change", r.text
    ch = got(app, w, "changes")[0]
    assert (ch["additional_amount"], ch["status"], ch["description"], len(got(app, w, "changes"))) == ("250.00", "pending", "ברז", 1)


def test_with_two_open_additions_nothing_is_changed_by_guess(app):
    w = job(app, customer(app))
    addition(app, w)
    addition(app, w, "כיור", "300.00")
    script(app).add([call("propose_update_change", work_order_id=w["id"], items=[{"description": "ברז", "amount": "250", "kind": "part"}])])
    r = Talk(app, ids={"work_order_id": w["id"]}).send("תשנה את התוספת למאתיים חמישים")
    assert not r["cards"] or not r["cards"][0]["ready"], r["say"]


def test_send_again_needs_something_waiting_and_a_press(app):
    w = job(app, customer(app))
    script(app).add([call("propose_send_again", work_order_id=w["id"])])
    t = Talk(app, ids={"work_order_id": w["id"]})
    r = t.send("תשלח לה שוב")
    assert not r["cards"] or not r["cards"][0]["ready"], r["say"]
    addition(app, w)
    t = Talk(app, ids={"work_order_id": w["id"]})
    script(app).add([call("propose_send_again", work_order_id=w["id"])])
    card = t.send("תשלח לה שוב")["cards"][-1]
    assert card["sensitive"] and card["ready"] and t.press(card).json()["after"]["message"] == "again"


def test_how_it_works_is_opened(app):
    assert Talk(app).send("איך זה עובד?")["intro"] is True and not script(app).seen


def test_a_draft_left_by_a_failed_submit_can_be_sent_again(app):
    w = job(app, customer(app))
    addition(app, w, send=False)
    script(app).add([call("propose_update_change", work_order_id=w["id"])])
    t = Talk(app, ids={"work_order_id": w["id"]})
    t.send("תשלח את התוספת ששמרתי")
    assert t.cards[-1]["ready"], t.last["say"]
    assert t.press().status_code == 200
    assert [x["status"] for x in got(app, w, "changes")] == ["pending"]
