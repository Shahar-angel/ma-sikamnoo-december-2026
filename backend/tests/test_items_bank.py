"""The phrase bank on the rule fallback (the safety net) and the wiring of a correction sentence. The bank is a regression test: it is not tuned to define coverage."""
import asyncio
from datetime import datetime, timezone

import pytest

from app.agents.mock import MockEngine
from tests.live.items_bank import BANK

NOW = datetime(2026, 12, 9, 8, 0, tzinfo=timezone.utc)
assert len(BANK) >= 25


def run(task, text, previous=None):
    return asyncio.run(MockEngine().run(task, {"text": text, "now": NOW, "previous": previous}))


def norm(items):
    return [(i["kind"], i["description"], i["amount"]) for i in items]


@pytest.mark.parametrize("text,items,vat", BANK)
def test_rules_read_the_bank(text, items, vat):
    r = run("change", text)
    assert r["data"], (text, r["question"])
    assert norm(r["data"]["items"]) == items, text  # several priced things are never merged into one
    if vat is not None:
        assert r["data"]["add_vat"] is vat


def test_vat_said_included_is_never_added_on_top():
    r = run("change", "ברז 200 ועבודה 100 כולל מע\"מ")
    assert not r["data"] and "מע" in r["question"]  # the card asks, nothing is computed twice


def test_correction_sentence_changes_one_row_and_keeps_the_rest():
    prev = [{"kind": "part", "description": "ברז", "amount": "200.00"}, {"kind": "labor", "description": "עבודה", "amount": "100.00"}]
    for task in ("change", "estimate"):
        r = run(task, "הברז 250 לא 200", prev)
        assert norm(r["data"]["items"]) == [("part", "ברז", "250.00"), ("labor", "עבודה", "100.00")]
    r = run("change", "תוסיף עוד אטם 30", prev)
    assert norm(r["data"]["items"]) == [("part", "ברז", "200.00"), ("labor", "עבודה", "100.00"), ("part", "אטם", "30.00")]


# ---- the model decides first: the wiring (a fake client; the real model runs only in tests/live/eval_items.py) ----
import json  # noqa: E402
from types import SimpleNamespace as NS  # noqa: E402

from app.agents.openai_engine import OpenAIEngine  # noqa: E402


class Fake:
    def __init__(self, reply):
        self.reply, self.seen = reply, []
        self.responses = NS(create=self.create)

    async def create(self, **kw):
        self.seen.append(kw)
        return NS(status="completed", output=[NS(type="message", content=[NS(type="output_text")])], output_text=json.dumps(self.reply))


def test_model_first_for_reschedule_and_completion_and_corrections_carry_the_previous_rows():
    f = Fake({"delay_minutes": 25, "local_datetime": None})
    r = asyncio.run(OpenAIEngine(client=f).run("reschedule", {"text": "אני בדרך, עוד קצת", "now": NOW}))
    assert r["engine"] == "openai" and r["data"] == {"delay_minutes": 25, "starts_at": None}  # the rules would not have understood this text
    f = Fake({"delay_minutes": None, "local_datetime": "2026-12-10T10:00"})
    assert asyncio.run(OpenAIEngine(client=f).run("reschedule", {"text": "מחר בעשר", "now": NOW}))["data"]["starts_at"] == "2026-12-10T08:00:00Z"
    f = Fake({"lines": ["החלפנו ברז במטבח", "הכול נבדק ועובד"]})
    r = asyncio.run(OpenAIEngine(client=f).run("completion", {"text": "אה כאילו החלפתי ברז ובדקתי", "now": NOW}))
    assert r["engine"] == "openai" and r["data"]["lines"] == ["החלפנו ברז במטבח", "הכול נבדק ועובד"]
    prev = [{"kind": "part", "description": "ברז", "amount": "200.00"}]
    f = Fake({"items": [{"kind": "part", "description": "ברז", "amount": "250"}], "vat": "not_said", "overrun_cap": None, "finding": None, "when_kind": None, "when_local_datetime": None, "unsure": []})
    r = asyncio.run(OpenAIEngine(client=f).run("change", {"text": "הברז 250 לא 200", "now": NOW, "previous": prev}))
    assert r["data"]["items"][0]["amount"] == "250.00" and "<previous>" in f.seen[0]["input"] and "ברז" in f.seen[0]["input"]


def test_model_unpriced_row_stays_empty_and_no_key_falls_back_to_the_rules():
    raw = {"items": [{"kind": "part", "description": "ברז", "amount": None}, {"kind": "labor", "description": "עבודה", "amount": "100"}], "vat": "plus_vat",
           "overrun_cap": None, "finding": None, "when_kind": None, "when_local_datetime": None, "unsure": []}
    r = asyncio.run(OpenAIEngine(client=Fake(raw)).run("change", {"text": "ברז ועבודה 100", "now": NOW}))
    assert [(i["description"], i["amount"]) for i in r["data"]["items"]] == [("ברז", None), ("עבודה", "100.00")]
    r = asyncio.run(OpenAIEngine("").run("reschedule", {"text": "אני מאחר בחצי שעה", "now": NOW}))
    assert r["data"]["delay_minutes"] == 30 and r["engine"] != "openai"
