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
