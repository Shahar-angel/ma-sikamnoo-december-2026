"""Findings of the security review of the agent (30.12.2026). Each was reproduced first."""
import asyncio
import uuid
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from app.services.agent.api import Api
from app.services.live import Live
from tests.agent_helpers import API, Script, Talk, call, live_on, text
from tests.conftest import A, hdr
from tests.test_agent import app, customer, job, script, tomorrow  # noqa: F401


def estimate(c, w, amount):
    r = c.post(f"{API}/work-orders/{w['id']}/agreements", json={"items": [{"kind": "labor", "description": "x", "amount": amount}], "add_vat": False, "is_estimate": True, "terms": "t"}, headers=hdr())
    assert r.status_code == 201, r.text
    return r.json()


def proposed(c, w, action, said="תעשה את זה"):
    t = Talk(c, ids={"work_order_id": w["id"]})
    script(c).add([call(f"propose_{action}", work_order_id=w["id"])])
    return t, t.send(said)["cards"][0]


def test_a_press_never_sends_an_estimate_that_replaced_the_one_on_the_card(app, fake):
    w = job(app, customer(app))
    estimate(app, w, "500.00")
    t, card = proposed(app, w, "send_estimate")
    estimate(app, w, "9000.00")
    r = t.press(card)
    assert r.status_code == 409 and "הכרטיס השתנה" in r.json()["error"]["message"]
    assert {a["status"] for a in fake.tables["work_agreements"]} == {"draft"}  # nothing was sent
    fresh = app.get(f"{API}/agent/items", headers=hdr()).json()["cards"][0]
    assert fresh["rev"] > card["rev"] and "9000" in str(fresh["lines"])
    assert t.press(fresh).status_code == 200  # seen and pressed again
    assert sorted(a["status"] for a in fake.tables["work_agreements"]) == ["draft", "pending"]


def test_a_cancel_card_never_cancels_another_visit(app, fake):
    w = job(app, customer(app))
    for h in (10, 15):
        r = app.post(f"{API}/work-orders/{w['id']}/appointments", json={"kind": "work", "starts_at": (datetime.now(timezone.utc) + timedelta(days=1, hours=h)).replace(second=0, microsecond=0).isoformat()}, headers=hdr())
        assert r.status_code == 201, r.text
    t, card = proposed(app, w, "cancel_visit")
    min(fake.tables["appointments"], key=lambda a: a["starts_at"])["status"] = "declined"  # the customer answered through their link
    assert t.press(card).status_code == 409
    assert not [a for a in fake.tables["appointments"] if a["status"] == "cancelled"]


@pytest.mark.parametrize("action,seed", [("withdraw_estimate", "pending"), ("revoke_permission", "permission"), ("cancel_change", "change")])
def test_the_card_shows_what_is_acted_on(app, fake, action, seed):
    w = job(app, customer(app))
    if seed == "pending":
        a = estimate(app, w, "500.00")
        assert app.post(f"{API}/agreements/{a['id']}/submit", json={"version": a["version"]}, headers=hdr()).status_code == 200
    elif seed == "permission":
        assert app.post(f"{API}/work-orders/{w['id']}/permissions", json={"maximum_amount": "500", "permitted_scope": "חלפים"}, headers=hdr()).status_code == 201
    else:
        assert app.post(f"{API}/work-orders/{w['id']}/changes", json={"description": "חלק", "items": [{"kind": "part", "description": "חלק", "amount": "500"}], "add_vat": False}, headers=hdr()).status_code == 201
    _, card = proposed(app, w, action)
    assert any(line["money"] and "500" in line["value"] for line in card["lines"]), card["lines"]


def test_one_yes_approves_one_card(app, fake):
    t = Talk(app)
    script(app).add([call("propose_create_customer", full_name="רון", phone="050-4445555", address="העצמאות 9"),
                     call("propose_create_customer", full_name="גיל", phone="050-1231231", address="רוטשילד 1")])
    t.send("לקוח רון 0504445555 העצמאות 9 ולקוח גיל 0501231231 רוטשילד 1")
    r = t.send("נכון")
    before = len(fake.tables["customers"])
    body = {"request_id": str(uuid.uuid4()), "transcript": t.turns, "screen": "home", "ids": {}, "cards": [{"id": c["id"], "rev": c["rev"]} for c in r["cards"]]}
    assert app.post(f"{API}/agent/turn", json=body, headers=hdr()).status_code == 200  # a second delegation of the same words
    assert len(fake.tables["customers"]) == before


def test_an_unexpected_failure_never_reads_as_saved(app, fake, monkeypatch):
    t = Talk(app)
    script(app).add([call("propose_create_customer", full_name="גיל", phone="050-1231231", address="רוטשילד 1")])
    card = t.send("לקוח גיל טלפון 0501231231 רוטשילד 1")["cards"][0]
    orig = Api.call

    async def boom(self, method, path, body=None):
        if method == "POST":
            raise RuntimeError("x")
        return await orig(self, method, path, body)

    monkeypatch.setattr(Api, "call", boom)
    try:
        assert t.press(card).status_code >= 500
    except RuntimeError:
        pass
    monkeypatch.setattr(Api, "call", orig)
    again = app.get(f"{API}/agent/items", headers=hdr()).json()["cards"][0]
    r = t.press(again)
    assert r.status_code == 200 and not r.json()["already"] and [c["full_name"] for c in fake.tables["customers"]] == ["גיל"]


def test_dropped_and_expired_items_keep_no_details(app, fake):
    t = Talk(app)
    script(app).add([call("propose_create_customer", full_name="גיל", phone="050-1231231", address="רוטשילד 1")])
    card = t.send("לקוח גיל טלפון 0501231231 רוטשילד 1")["cards"][0]
    assert app.post(f"{API}/agent/items/{card['id']}/drop", json={"rev": card["rev"]}, headers=hdr()).status_code == 200
    script(app).add([call("propose_create_customer", full_name="רון", phone="050-4445555")])
    t.send("לקוח רון 0504445555")
    fake.tables["ai_tasks"][-1]["expires_at"] = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
    assert app.get(f"{API}/agent/items", headers=hdr()).json()["items"] == []
    stored = str([r["result"] for r in fake.tables["ai_tasks"]])
    assert not any(x in stored for x in ("גיל", "רון", "050", "רוטשילד")), stored


def test_the_brain_has_a_cap_for_everyone_together(app, fake):
    fake.usage["agent:all"] = 2000
    r = app.post(f"{API}/agent/turn", json={"request_id": str(uuid.uuid4()), "start": True}, headers=hdr())
    assert r.status_code == 429


def test_collected_runs_once_a_turn(app, fake):
    script(app).add([call("collected", period="החודש"), call("collected", period="השנה")], [text("x")])
    n, orig = [], Api.call

    async def counting(self, method, path, body=None):
        n.append(path)
        return await orig(self, method, path, body)

    Api.call = counting
    try:
        Talk(app).send("כמה גביתי")
    finally:
        Api.call = orig
    assert len([p for p in n if p.startswith("/work-orders?status=completed")]) == 1


def test_a_404_from_hangup_is_not_a_stop_and_refunds_nothing(monkeypatch):
    async def nap(_):
        pass

    async def run():
        async def ws(*_):
            return False

        def handle(r):
            return httpx.Response(404) if r.url.path.endswith("hangup") else httpx.Response(201, json={"session": {"id": "s1"}, "transport": {"sdp": "v=0"}})

        live, refunds = Live("k", "m", "v", 600, httpx.AsyncClient(transport=httpx.MockTransport(handle)), ws_close=ws), []

        async def charge():
            async def settle(n):
                refunds.append(n)
            return 600, settle

        ours, _, _ = await live.start("u", "v=0", charge)
        monkeypatch.setattr("app.services.live.asyncio.sleep", nap)
        await live.end("u", ours)
        assert refunds == [] and not await live.stop("s1")

    asyncio.run(run())
