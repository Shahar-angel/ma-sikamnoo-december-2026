"""Live evaluation of the addition/estimate reading against the real model: the phrase bank in tests/live/items_bank.py. COSTS MONEY (one call per phrase):
the owner approves every run. Skipped (exit 0) without OPENAI_API_KEY. Never prints the key.   cd backend && .venv/Scripts/python.exe -m tests.live.eval_items"""
import asyncio
import os
import sys
from datetime import datetime, timezone

from app.agents.openai_engine import OpenAIEngine
from tests.live.items_bank import BANK

PASS_LINE = int(len(BANK) * 0.9)
NOW = datetime(2026, 12, 9, 8, 0, tzinfo=timezone.utc)


async def main() -> int:
    key = os.environ.get("OPENAI_API_KEY")
    if not key:
        print("skipped: no OPENAI_API_KEY")
        return 0
    eng, ok = OpenAIEngine(key, **({"model": os.environ["OPENAI_MODEL"]} if os.environ.get("OPENAI_MODEL") else {})), 0
    for text, items, vat in BANK:
        r = await eng.run("change", {"text": text, "now": NOW})
        got = [(i["kind"], i["description"], i["amount"]) for i in (r["data"] or {}).get("items") or []]
        good = items == got and (vat is None or (r["data"] or {}).get("add_vat") is vat)
        ok += good
        print("ok  " if good else "FAIL", r["engine"], text, "" if good else got)
    print(f"{ok}/{len(BANK)} (pass line {PASS_LINE})")
    return 0 if ok >= PASS_LINE else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
