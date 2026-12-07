"""Live evaluation of the opening proposal against the real OpenAI model: runs the phrase bank plus the owner's own phrasings and prints a pass table.
COSTS MONEY (one Claude call per phrase): the owner approves every run. Skipped (exit 0) unless OPENAI_API_KEY exists. Never prints the key.
    cd backend && .venv/Scripts/python.exe -m tests.live.eval_opening"""
import asyncio
import os
import sys
from datetime import datetime, timezone

from app.agents.openai_engine import OpenAIEngine
from tests.live.eval_bank import BANK as BANK20, PASS_LINE, grade
from tests.test_opening import BANK

OWNER = [  # (text, expected subset): the key checks of the owner's phrasings
    ("שם הלקוחה מירב כתובת הגפן 5 רעננה טלפון 0521234567 תקלה בדוד", dict(name="מירב", phone="052-1234567", address="הגפן 5 רעננה")),
    ("מירב מרעננה, הדוד לא מחמם", dict(name="מירב", address="רעננה")),
    ("אלדד, דוד לא מחמם, נקבע אבחון ל-8 בדצמבר בשעה 10", dict(name="אלדד", visit=("diagnosis", "08.12.2026 10:00"))),
    ("אבי שטרית\nנזילה בתקרה\nרעף 100 ש\"ח\nחומר 200\nעבודה 300\nטלפון 054-12309876\nהסיגליות 11 רחובות\nללא בדיקת אבחון\nקבענו תיקון יום שלישי 12.12.2026, שעה 16:30",
     dict(name="אבי שטרית", address="הסיגליות 11 רחובות", phone="05412309876", visit=("work", "12.12.2026 16:30"),
          items=[("part", "רעף", "100.00"), ("part", "חומר", "200.00"), ("labor", "עבודה", "300.00")])),
    ("אה רגע, כן, אני דני, חמש אפס... לא רגע, אפס חמש שתיים 7654321, ברז דולף אצל הרצל 10, ככה בערך, מאה וחמישים שקל, מחר בעשר", dict(name="דני", phone="052-7654321", address="הרצל 10", items=[("labor", "עבודה", "150.00")])),
    ("יוסי  כהן  נזילה בכיור   רמת גן ביאליק 4 ... חלקים 1200 שקל ועוד 300 על העבודה", dict(name="יוסי כהן", address="ביאליק 4 רמת גן", items=[("part", "חלקים", "1200.00"), ("labor", "עבודה", "300.00")])),
    ("שלום שלום מה נשמע, זה אלון, הבוילר מקולקל, טלפון אפס חמש ארבע אחד שתיים שלוש ארבע חמש שש שבע", dict(name="אלון", phone="054-1234567")),
    ("רותי ניאגרה אבוא לאבחן ביום חמישי בשמונה בערב", dict(name="רותי", visit=("diagnosis", "10.12.2026 20:00"))),
    ("מוטי סתימה בלי אבחון מחר בתשע תיקון ארבע מאות שקל", dict(name="מוטי", visit=("work", "05.12.2026 09:00"), items=[("labor", "עבודה", "400.00")])),
    ("גילי ברז דולף הגפן 5 רעננה טלפון 0541234567 לא סליחה 0541234568", dict(name="גילי", phone="054-1234568", address="הגפן 5 רעננה")),
    ("נועה אממ סתימה בכיור המטבח ברחוב הנשיא 3 חיפה מחר בעשר ביקור עבודה", dict(name="נועה", address="רחוב הנשיא 3 חיפה", visit=("work", "05.12.2026 10:00"))),
    ("דינה, נזילה בתקרה, חלק 80, עבודה 120 סך הכל מאתיים, ועוד מעמ", dict(name="דינה", items=[("part", "חלק", "80.00"), ("labor", "עבודה", "120.00")], vat=True)),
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
            "visit": (vis["kind"], vis["local"]) if vis else None, "fee": (d["diagnosis"] or {}).get("net_amount"), "internal_note": d.get("internal_note"), "q": d["question"], "fallback": d.get("ai_fallback", False)}


async def run_bank(call) -> tuple[int, list[str]]:
    """The fixed 20-case bank through `call(text) -> engine result`. Returns (passed, failure lines). Real model: only from main(), when the owner runs it."""
    passed, fails = 0, []
    for c in BANK20:
        got = shape(await call(c["text"]))
        bad = grade(got, c["want"])
        if got.get("fallback"):
            bad = ["rules(fallback)"]
        if bad:
            fails.append(f"{','.join(bad)} | {c['text'][:60]}")
        else:
            passed += 1
    return passed, fails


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
    ok, fails = await run_bank(lambda t: eng.run("propose_work_order", {"text": t, "now": NOW}))
    print(f"\nfixed bank: {ok}/20 (pass line {PASS_LINE}/20)")
    for f in fails:
        print("  FAIL", f)
    return 1 if hard or ok < PASS_LINE else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
