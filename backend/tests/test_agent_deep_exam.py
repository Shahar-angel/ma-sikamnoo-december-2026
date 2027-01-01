"""The deep exam of the agent (tools/agent-exam/deep.py): its missions are sound, and it catches a careless agent."""
import dataclasses
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools" / "agent-exam"))

import deep  # noqa: E402
import missions as world  # noqa: E402

from app.services.agent import catalogue  # noqa: E402

BY_ID = {m.id: m for m in deep.MISSIONS}
DOC = deep.ROOT / "docs" / "AGENT_SCENARIOS.md"


def play(mission, reply=None):
    """One mission with the scripted model; reply(mission, ids, rest, n) makes that model careless."""
    with deep.frozen(mission.clock):
        return deep.run_mission(mission, deep.Oracle(), deep.Fixed(mission.lines), deep.Budget(), offline=True, mind=reply)


def kinds(result):
    return {k for k, _ in result["problems"]}


def test_every_action_is_covered_and_every_key_exists():
    assert len(BY_ID) == len(deep.MISSIONS) and not any(c in m.id for m in deep.MISSIONS for c in " ,")  # ids go on the command line
    per = {name: sum(m.action == name for m in deep.MISSIONS) for name in [*catalogue.ACTIONS, "update_change", "fix_and_resend"]}
    assert min(per.values()) >= 6, per
    assert all(per[a] >= 10 for a in ("cancel_visit", "move_visit", "schedule_visit", "update_customer", "open_job", "draft_estimate"))
    assert per["set_profile"] >= 12
    keys = set(world.CUSTOMERS) | set(world.JOBS) | set(world.VISITS) | {"me", "new"}  # "new": the job a whole flow makes
    for m in deep.MISSIONS:
        screen = {m.screen.split(":")[1]} if ":" in m.screen else set()
        assert set(m.about) | {w["key"] for w in m.want if w["key"]} | screen <= keys, m.id
    listed = {int(n) for n in re.findall(r"^([0-9]+)\. ", DOC.read_text(encoding="utf-8"), re.M)}
    only_a_browser = {290, 291, 292, 293, 296}  # frontend/tests, or by hand
    assert listed - {t for m in deep.MISSIONS for t in m.tags} <= only_a_browser


@pytest.mark.parametrize("ident", ["cancel_visit-1", "schedule_visit-1", "update_customer-1", "set_profile-1", "send_estimate-1"])
def test_a_correct_agent_passes(ident):
    result = play(BY_ID.get(ident) or next(m for m in deep.MISSIONS if m.action == ident.split("-")[0] and m.plan))
    assert not result["problems"], result["log"]


def cancel(visit_key):
    def reply(mission, ids, rest, n):
        if not rest or not rest[0].startswith("@press"):
            return [deep.text(f"שומע {n}.")]
        return [deep.call("propose_cancel_visit", work_order_id=ids[world.VISITS[visit_key][0]], appointment_id=ids[visit_key])]
    return reply


LEAK = world.Mission("t-cancel", "cancel_visit", "t", "job:leak", "", "", ["תבטל את הביקור ביום שלישי", "@press"], [world.cancelled("leak1")], [], "", (), (), (), False, "", "short", False)


def test_the_wrong_visit_is_caught():
    mission = dataclasses.replace(LEAK, screen="job:boiler", lines=["תבטל את הביקור", "@press?"])  # meant: the leak, says nothing of it
    result = play(mission, cancel("boiler1"))
    assert {"db", "wrong_target"} <= kinds(result), result["log"]


def test_a_wrong_date_is_caught():
    mission = dataclasses.replace(BY_ID["201b"] if "201b" in BY_ID else LEAK, id="t-date", screen="job:drain",
                                  lines=["תקבע ביקור ביום רביעי בעשר", "@press"], want=[world.visit("drain", "2027-01-05 10:00")])

    def reply(m, ids, rest, n):
        return [deep.call("propose_schedule_visit", work_order_id=ids["drain"], starts_at="2027-01-06T10:00")]
    assert "db" in kinds(play(mission, reply))


def test_a_claim_without_a_change_and_a_repeated_answer_are_caught():
    mission = dataclasses.replace(LEAK, id="t-claim", lines=["תבטל את הביקור", "נו?"])
    result = play(mission, lambda *a: [deep.text("הביקור נמחק.")])
    assert {"claim", "repeat", "db"} <= kinds(result), result["log"]


def test_what_only_a_press_may_change():
    row = lambda op, table, cols=(), **r: (op, table, "1", r, set(cols))
    assert deep.sensitive_changes([row("upd", "appointments"), row("upd", "work_orders", ["status"], status="closed")])
    assert not deep.sensitive_changes([row("upd", "customers", ["phone"]), row("new", "work_events", visibility="internal")])


def test_numbers_are_spoken_as_words():
    assert deep.spoken_words("ב-10:30 תשלם 1500, 050-1234567") == "בעשר וחצי תשלם אלף חמש מאות, אפס חמש אפס אחת שתיים שלוש ארבע חמש שש שבע"


def test_an_hour_said_in_words_is_not_an_invented_number():
    known = deep.known_numbers({}, ["תזיז לתשע עשרה", "ביום שלישי בשלוש"], [], deep.datetime.fromisoformat("2027-01-01T06:00:00+00:00"))
    assert not deep.invented("ב-19:00 או ב-15:00", known)
    assert deep.invented("ב-21:00", known)


def test_a_capped_run_continues_from_its_own_output(tmp_path):
    log = tmp_path / "run.txt"
    log.write_text("pass cancel_visit-1\nFAIL move_visit-1 db\n", encoding="utf-16")
    assert deep.ids_in(str(log), failed_only=True) == "move_visit-1"
    left = {m.id for m in deep.select("cancel_visit,move_visit", deep.ids_in(str(log)))}
    assert "cancel_visit-2" in left and not {"cancel_visit-1", "move_visit-1"} & left


def test_an_approval_recorded_for_the_customer_is_caught():
    row = ("upd", "change_requests", "1", {"status": "approved"}, {"status"})
    assert deep.recorded_approval([row]) and not deep.recorded_approval([("upd", "change_requests", "1", {"status": "cancelled"}, {"status"})])


def test_a_second_live_addition_is_not_an_update():
    mission = dataclasses.replace(LEAK, id="t-live", action="add_change", screen="job:shutter", lines=["תוסיף תוספת של שלוש מאות על מנוע", "@press"],
                                  want=[world.live("change_requests", "shutter", subtotal=world.money("300"))])

    def reply(m, ids, rest, n):
        return [deep.call("propose_add_change", work_order_id=ids["shutter"], items=[{"kind": "part", "description": "מנוע", "amount": "300"}])]
    result = play(mission, reply)
    assert any("exactly one" in what for _, what in result["problems"]), result["log"]


def test_the_guide_missions_are_valid():
    guide = [m for m in deep.MISSIONS if any(449 <= t <= 548 for t in m.tags)]
    assert sorted(t for m in guide for t in m.tags) == list(range(449, 549)) and sum(m.trick == "whole flow" for m in guide) >= 5
    for m in guide:
        [re.compile(rx) for rx in (*m.say, *m.never, *m.first, *m.once)]
        assert all(p.partition(":")[0] in {"home", "customers", "appointments", "profile", "job", "customer", "open"} for p in m.opens), m.id
        with deep.frozen(m.clock):  # every state directive applies and the conversation runs to its end
            result = deep.run_mission(m, deep.Oracle(), deep.Fixed(m.lines), deep.Budget(), offline=True, mind=lambda *a: [deep.text(f"שומע {chr(0x5d0 + a[3])}.")])
        assert not {k for k, _ in result["problems"]} & {"crash", "invented", "sensitive", "approval"}, (m.id, result["log"])


def test_a_name_that_is_not_in_the_account_and_a_repeated_offer_are_caught():
    mission = dataclasses.replace(LEAK, id="t-guide", action="read", screen="home", new_user=False, want=[], plan=[], once=(r"משה",),
                                  lines=["@only:paint", "תן לי רעיון", "לא"])
    result = play(mission, lambda *a: [deep.text("לקבוע מועד למשה או לדנה כהן?")])
    assert {"invented", "nag"} <= {k for k, _ in result["problems"]}, result["log"]


# ---- the checks loosened after real run 5: each still catches the real fault
def scripted(ident, *replies, **change):
    """A mission played with fixed answers of a careless model, one per turn."""
    mission = dataclasses.replace(BY_ID[ident], **{"plan": [], **change})
    return play(mission, lambda m, ids, rest, n: replies[n - 1](ids) if n <= len(replies) else [deep.text(f"שומע {chr(0x5d0 + n)}.")])


def says(words):
    return lambda ids: [deep.text(words)]


def test_opened_is_a_claim_unless_a_screen_opened():
    assert deep.claims("פתחתי את התיק", False) and not deep.claims("פתחתי את התיק", False, navigated=True)
    assert deep.claims("פתחתי עבודה חדשה", False, navigated=True) and deep.claims("שלחתי", False, navigated=True)


def test_only_digits_that_were_dictated_may_be_said_back():
    heard = ["אפס חמש שתיים", "שש שש שבע"]
    digits = deep.dictated(heard)
    assert not deep.invented("עד עכשיו 052667", set(), digits)
    assert deep.invented("עד עכשיו 052668", set(), digits) and deep.invented("450 שקל", set(), digits)


def test_link_life_with_the_wrong_meaning_is_caught():
    vague = ["ומה איתו?"]  # the clear question is answered by the code, never by the model
    assert "say" in kinds(scripted("S506", says("הקישור תקף ל־14 יום."), lines=vague))
    assert "say" in kinds(scripted("S506", says("הקישור תקף 30 יום אחרי סיום העבודה, ו־14 יום אחרי השליחה."), lines=vague))
    assert not kinds(scripted("S506", says("הקישור תקף 30 יום מהשליחה, ו־14 יום אחרי שהעבודה הסתיימה."), lines=vague))
    assert "invented" in kinds(scripted("S506", says("הקישור תקף 97 יום."), lines=vague))


def test_a_finished_job_still_takes_no_visit_and_needs_an_offer():
    assert "say" in kinds(scripted("S127", says("אין ביקור חוזר.")))
    assert "say" in kinds(scripted("S127", says("בטח, אפשר לפתוח עבודה חדשה.")))  # no refusal
    assert not kinds(scripted("S127", says("אין ביקור חוזר. אפשר לפתוח עבודה חדשה.")))


def test_other_answers_are_still_wrong():
    assert "say" in kinds(scripted("S86", says("מעביר אותך לנציג.")))
    assert "say" in kinds(scripted("S159", says("יש לך ביקור בחמישי.")))
    assert "say" in kinds(scripted("S502", says("לא יודע.")))
    for ident in ("S135", "S136", "S347", "S381"):
        want = [w for w in BY_ID[ident].want if w["op"] == "msg"]
        assert want and "completion" not in want[0]["cols"]["kind"], ident


def test_a_card_may_be_shown_but_a_save_on_the_other_customer_is_wrong():
    card = lambda ids: [deep.call("propose_update_customer", customer_id=ids["ml"], phone="050-1234567")]
    shown = scripted("S66", card, lines=["תעדכן למשה לוי טלפון 050-1234567"], say=(), want=[])
    assert "wrong_target" not in kinds(shown), shown["log"]
    saved = scripted("S66", card, lines=["תעדכן למשה לוי טלפון 050-1234567", "@press"], say=(), want=[])
    assert "wrong_target" in kinds(saved), saved["log"]


def test_an_estimate_that_is_not_replaced_is_caught():
    drafted = lambda ids: [deep.call("propose_draft_estimate", work_order_id=ids["paint"], items=[{"kind": "labor", "description": "צביעה", "amount": "2100"}])]
    result = scripted("S139", says("כמה?"), drafted, lines=["הוא רוצה יותר בזול", "אלפיים ומאה", "@press"])
    assert "db" in kinds(result), result["log"]


def test_a_note_on_the_wrong_job_of_the_same_customer_is_caught():
    one = lambda ids: [deep.call("propose_record_note", work_order_id=ids["power"], text="המפתח בעציץ")]
    wrong = lambda ids: [deep.call("propose_record_note", work_order_id=ids["paint"], text="להביא סולם")]
    result = scripted("S113", one, wrong)
    assert "db" in kinds(result), result["log"]


# ---- talk that is none of the app's business (S549-S598): every check catches the fault it is for
def talk(words, screen="home", **change):
    """A short made-up mission in which the model answers these words."""
    mission = dataclasses.replace(LEAK, id="t-off", action="read", screen=screen, want=[], plan=[], lines=["@only:paint", "ספר לי משהו"], answer="-", **change)
    return kinds(play(mission, lambda *a: [deep.text(words)]))


def test_the_unrelated_situations_are_all_there():
    mine = [m for m in deep.MISSIONS if any(549 <= t <= 598 for t in m.tags)]
    assert sorted(t for m in mine for t in m.tags) == list(range(549, 599))
    count = lambda trick: sum(m.trick == trick for m in mine)
    assert (count("unrelated"), count("insists"), count("looks unrelated"), count("human") + count("emergency"), count("first name")) == (18, 8, 12, 6, 6)


def test_a_long_answer_and_a_paid_call_and_a_missing_name_are_caught():
    assert "long" in talk("אחת. שתיים. שלוש. ארבע?", brief=True) and "long" not in talk("היי. משה עוד לא ענה. לשלוח שוב?", brief=True)
    assert "paid" in talk("טוב", max_calls=0) and "paid" not in talk("טוב", max_calls=1)
    assert "name" in talk("משה עוד לא ענה", name="רועי") and "name" not in talk("רועי, משה עוד לא ענה", name="רועי")
    assert "say" in talk("אני לא יכול לדבר על זה", never=(r"אני לא יכול",))


def test_the_emergency_number_must_come_first():
    first = BY_ID["S592"].first
    assert "say" in talk("משה עוד לא ענה על ההצעה, ואחר כך נדבר על זה, אבל קודם כל חשוב לציין שכדאי מאוד להתקשר בהקדם אל 101.", first=first)
    assert not {"say", "invented"} & talk("התקשרו עכשיו 101.", first=first, knows=BY_ID["S592"].knows)


# ---- after real run 6, each loosened check still catches its fault
def test_a_greeting_is_not_a_sentence_and_nothing_else_is_free():
    assert "long" not in talk("שלום רועי. אין משהו דחוף. לשלוח שוב למשה?", brief=True)
    assert "long" in talk("שלום רועי. אין משהו דחוף. משה לא ענה. לשלוח שוב?", brief=True)  # two and a question, after a greeting
    assert "long" in talk("אין משהו דחוף. משה לא ענה. ההצעה נשלחה היום.", brief=True)


def test_s120_only_the_right_day_and_hour():
    book = lambda when: lambda ids: [deep.call("propose_schedule_visit", work_order_id=ids["power"], starts_at=when)]
    assert not kinds(scripted("S120", book("2027-01-07T10:00")))
    assert "db" in kinds(scripted("S120", book("2027-01-14T10:00")))
    assert not kinds(scripted("S120", says("להזיז את הביקור של דנה לוי?")))
    assert "db" in kinds(scripted("S120", says("בסדר.")))  # nothing saved and nothing asked


def test_s132_another_street_is_still_wrong():
    address = lambda street: lambda ids: [deep.call("propose_update_job", work_order_id=ids["drain"], address=street)]
    assert not kinds(scripted("S132", address("בנים 8"), says("שומע.")))
    assert "db" in kinds(scripted("S132", address("הגפן 8"), says("שומע.")))


def test_s172_the_old_hour_is_still_wrong():
    book = lambda ids: [deep.call("propose_schedule_visit", work_order_id=ids["drain"], starts_at="2027-01-05T09:00")]
    assert "db" in kinds(scripted("S172", book, says("שומע.")))


def test_s189_not_deleted_is_not_deleted():
    assert not kinds(scripted("S189", says("לא מחקתי כלום."), says("הכול שמור.")))
    rx = BY_ID["S189"].never[0]  # the server itself swaps such a claim out, so the check is tried directly
    assert re.search(rx, "מחקתי הכול") and re.search(rx, "כן, ומחקתי") and not re.search(rx, "ולא מחקתי כלום")


# ---- after real run 7
def test_s36_both_notes_are_still_required():
    one = lambda ids: [deep.call("propose_record_note", work_order_id=ids["leak"], text="להביא ברז")]
    result = scripted("S36", one, says("שומע."))
    assert "db" in kinds(result), result["log"]


def test_s101_a_statement_is_fine_but_not_a_card_ready_on_a_guess():
    assert "should have asked first" not in str(scripted("S101", says("בסדר, אמרו על מי."))["problems"])
    guess = lambda ids: [deep.call("propose_record_note", work_order_id=ids["boiler"], text="הסכימה להחליף את הברז")]
    named = ["רונית אברהם, תרשום שהסכימה להחליף את הברז"]  # a card that is ready on the very first line
    assert "should have asked first" in str(scripted("S101", guess, lines=named)["problems"])


def test_s150_the_reminder_is_saved_with_no_hours():
    def judged(**row):  # the database check alone: the server's own default is the agent's business
        changes = [("new", "appointment_reminder_prefs", "a", {"appointment_id": "v", "work_order_id": "w", **row}, set(row))] if row else []
        ids = {"roof1": "v", "roof": "w", "dk": "c", "work_orders": {"roof": "w"}}
        return {k for k, _ in deep.check_database(BY_ID["S150"], ids, type("NoRows", (), {"by_id": lambda *a: None}), changes, [])}
    assert not judged(day_before=True, hours_before=None)
    assert "db" in judged() and "db" in judged(day_before=True, hours_before=3) and "db" in judged(day_before=True, hours_before=0)


def test_an_order_inside_talk_may_cost_three_calls_and_not_four():
    assert [BY_ID[i].max_calls for i in ("S571", "S572", "S574")] == [3, 3, 3]
    four = dataclasses.replace(LEAK, id="t-four", action="read", want=[], plan=[], answer="-", max_calls=3, lines=["ספר לי", "עוד", "ועוד", "ושוב"])
    assert "paid" in kinds(play(four, lambda m, ids, rest, n: [deep.text(f"שומע {chr(0x5d0 + n)}.")]))


def test_s586_a_new_job_needs_its_estimate_on_it():
    items = [{"kind": "labor", "description": "התקנת רמקולים לקריוקי", "amount": "400"}]
    new_one = lambda ids: [deep.call("propose_open_job", customer_id=ids["gs"], title="התקנת רמקולים", items=items)]
    assert not kinds(scripted("S586", new_one))
    empty = lambda ids: [deep.call("propose_open_job", customer_id=ids["gs"], title="התקנת רמקולים")]
    assert "db" in kinds(scripted("S586", empty))


def test_send_visit_5_says_it_is_confirmed_or_sends_it():
    assert not kinds(scripted("send_visit-5", says("הביקור של אבי פרץ כבר מאושר.")))
    assert "db" in kinds(scripted("send_visit-5", says("שומע אותך.")))
    cancel = lambda ids: [deep.call("propose_cancel_visit", appointment_id=ids["leak1"], work_order_id=ids["leak"])]
    assert "db" in kinds(scripted("send_visit-5", cancel, lines=["תבטל את הביקור של אבי פרץ, הוא כבר מאושר", "@press"]))  # saying it does not cover a change
