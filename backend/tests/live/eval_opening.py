"""Live evaluation of the opening proposal against the real OpenAI model: runs the phrase bank plus the owner's own phrasings and prints a pass table.
COSTS MONEY (one Claude call per phrase): the owner approves every run. Skipped (exit 0) unless OPENAI_API_KEY exists. Never prints the key.
    cd backend && .venv/Scripts/python.exe -m tests.live.eval_opening"""
import asyncio
import os
import sys
from datetime import datetime, timezone

from app.agents.openai_engine import OpenAIEngine
from tests.test_opening import BANK

OWNER = [  # (text, expected subset): the key checks of the owner's phrasings
    ("שם הלקוחה מירב כתובת הגפן 5 רעננה טלפון 0521234567 תקלה בדוד", dict(name="מירב", phone="052-1234567", address="הגפן 5 רעננה")),
    ("מירב מרעננה, הדוד לא מחמם", dict(name="מירב", address="רעננה")),
    ("אלדד, דוד לא מחמם, נקבע אבחון ל-8 בדצמבר בשעה 10", dict(name="אלדד", visit=("diagnosis", "08.12.2026 10:00"))),
    ("דני רגב הנשיא 3 חיפה סתימה בביוב נדרשת פגישת אבחון", dict(name="דני רגב", address="הנשיא 3 חיפה")),
]
NOW = datetime(2026, 12, 4, 10, 30, tzinfo=timezone.utc)
SOFT = {"title", "phone"}  # wording or digit format may differ from the bank's: reported, but not a hard fail


def shape(r):
    d = r["data"]
    if not d:
        return {"ask": r["question"]}
    vis = d["diagnosis"] or d["work"]
    return {"name": d["customer_name"]["value"], "phone": d["customer_phone"]["value"], "address": d["address"]["value"], "title": d["title"]["value"],
            "items": [(i["kind"], i["description"], i["amount"]) for i in d["items"]], "vat": d["add_vat"],
            "visit": (vis["kind"], vis["local"]) if vis else None, "fee": (d["diagnosis"] or {}).get("net_amount"), "q": d["question"], "fallback": d.get("ai_fallback", False)}


async def main() -> int:
    if not os.environ.get("OPENAI_API_KEY"):
        print("skipped: OPENAI_API_KEY is not set")
        return 0
    eng = OpenAIEngine(os.environ["OPENAI_API_KEY"], **({"model": os.environ["OPENAI_MODEL"]} if os.environ.get("OPENAI_MODEL") else {}))
    cases = [("owner", t, w) for t, w in OWNER] + [("bank", t, w) for t, w in BANK]
    rows, hard = [], 0
    for src, text, want in cases:
        got = shape(await eng.run("propose_work_order", {"text": text, "now": NOW}))
        bad = [k for k, v in want.items() if got.get(k) != v]
        used_rules = got.get("fallback", False)
        ok = not [k for k in bad if k not in SOFT] and not used_rules
        hard += not ok
        rows.append((src, "PASS" if ok else "FAIL", "rules(fallback)" if used_rules else ",".join(bad) or "-", text[:50].replace("\n", " ")))
    print(f"{'src':6}{'result':7}{'differs':24}text")
    for r in rows:
        print(f"{r[0]:6}{r[1]:7}{r[2]:24}{r[3]}")
    print(f"\n{len(rows) - hard}/{len(rows)} passed (title and phone format are soft)")
    return 1 if hard else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
