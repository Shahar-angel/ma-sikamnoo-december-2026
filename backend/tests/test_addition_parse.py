"""An addition typed in any word order is always one item per price (the owner's "ברז 200 עבודה 100" came out as one labor 100, 118 with VAT)."""
import asyncio
import json
from datetime import datetime, timezone
from types import SimpleNamespace as NS

import pytest

from app.agents.mock import MockEngine
from app.agents.openai_engine import OpenAIEngine

NOW = datetime(2026, 12, 9, 8, 0, tzinfo=timezone.utc)
TWO = [("part", "ברז", "200.00"), ("labor", "עבודה", "100.00")]


def rules(text):
    return asyncio.run(MockEngine().run("change", {"text": text, "now": NOW}))


@pytest.mark.parametrize("text", ["ברז 200 עבודה 100", "ברז ב-200 ועבודה 100", "200 על ברז ו-100 עבודה", "ברז מאתיים ועבודה מאה", "ברז 200 שקל, עבודה 100 שקל", "ברז 200 ועוד מע\"מ עבודה 100"])
def test_rules_give_two_items(text):
    d = rules(text)["data"]
    assert [(i["kind"], i["description"], i["amount"]) for i in d["items"]] == TWO and d["net_amount"] is None


def test_vat_follows_the_text_and_a_single_amount_still_works():
    assert rules("ברז 200 עבודה 100 בלי מע\"מ")["data"]["add_vat"] is False
    one = rules("צריך גם ברז, מאה חמישים")["data"]
    assert one["net_amount"] == "150.00" and one["items"] is None
    assert [i["amount"] for i in rules("חלק 100 עבודה 200")["data"]["items"]] == ["100.00", "200.00"]


class Fake:
    def __init__(self, reply):
        self.reply = reply
        self.responses = NS(create=self.create)

    async def create(self, **kw):
        return NS(status="completed", output=[NS(type="message", content=[NS(type="output_text")])], output_text=json.dumps(self.reply))


def test_model_two_items_and_fallback_to_rules_when_it_gives_none():
    raw = {"items": [{"kind": "part", "description": "ברז", "amount": "200"}, {"kind": "labor", "description": "עבודה", "amount": "100"}], "vat": "not_said",
           "overrun_cap": None, "finding": None, "when_kind": None, "when_local_datetime": None, "unsure": []}
    r = asyncio.run(OpenAIEngine(client=Fake(raw)).run("change", {"text": "ברז 200 עבודה 100", "now": NOW}))
    assert r["engine"] == "openai" and [(i["kind"], i["amount"]) for i in r["data"]["items"]] == [("part", "200.00"), ("labor", "100.00")]
    r = asyncio.run(OpenAIEngine(client=Fake({**raw, "items": []})).run("change", {"text": "ברז 200 עבודה 100", "now": NOW}))
    assert r["engine"] == "rules" and len(r["data"]["items"]) == 2
