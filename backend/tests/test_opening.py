"""The opening sentence (round 2 fixes): a bank of phrasings the mock engine must map to fields. Permanent regression tests; the first is the owner's own text."""
import asyncio
import time
from datetime import datetime, timezone

import pytest

from app.agents.mock import MockEngine

NOW = datetime(2026, 12, 4, 10, 30, tzinfo=timezone.utc)  # Friday 12:30 in Israel
ASK = "ביקור אבחון או מועד העבודה?"


def run(text):
    return asyncio.run(MockEngine().run("propose_work_order", {"text": text, "now": NOW}))


def got(text):
    r = run(text)
    if not r["data"]:
        return {"ask": r["question"]}
    d = r["data"]
    vis = d["diagnosis"] or d["work"]
    return {"name": d["customer_name"]["value"], "phone": d["customer_phone"]["value"], "address": d["address"]["value"], "title": d["title"]["value"],
            "items": [(i["kind"], i["description"], i["amount"]) for i in d["items"]], "vat": d["add_vat"],
            "visit": (vis["kind"], vis["local"]) if vis else None, "fee": (d["diagnosis"] or {}).get("net_amount"), "q": d["question"]}


OWNER = 'דנה כהן\nהרצלייה דרך רמתיים\nמדווחת על ישרותים שצריך להחליף ניאגרה 50 ש"ח\nעבודה 100 ש"ח\nיתבצע 5.12.2026 שעה 11:00'
PARTS = [("part", "ניאגרה", "50.00"), ("labor", "עבודה", "100.00")]
BANK = [  # (input, expected subset)
    (OWNER, dict(name="דנה כהן", address="הרצלייה דרך רמתיים", title="ישרותים שצריך להחליף ניאגרה", items=PARTS, vat=True, visit=("work", "05.12.2026 11:00"), q=None)),
    ('דנה כהן מדווחת על ישרותים שצריך להחליף ניאגרה 50 ש"ח עבודה 100 ש"ח בהרצליה דרך רמתיים יתבצע 5.12.2026 שעה 11:00',
     dict(name="דנה כהן", address="הרצליה דרך רמתיים", items=PARTS, visit=("work", "05.12.2026 11:00"))),
    ('דנה כהן, נזילה מתחת לכיור, הרצל 10, אבוא מחר בעשר, מאה ועוד מע"מ',  # the demo sentence: the same name, address and problem as before
     dict(name="דנה כהן", address="הרצל 10", title="נזילה מתחת לכיור", items=[("labor", "עבודה", "100.00")], vat=True, visit=("work", "05.12.2026 10:00"))),
    ('דנה כהן, אפס חמש אפס… הרצל 10. נזילה מתחת לכיור. אבוא לאבחן מחר בעשר, מאה שקל ועוד מע"מ',  # "אבחון" = the diagnosis visit, the amount is its fee
     dict(name="דנה כהן", address="הרצל 10", title="נזילה מתחת לכיור", items=[], visit=("diagnosis", "05.12.2026 10:00"), fee="100.00")),
    ("יעל ברק, נזילה בברז. אבוא לאבחן מחר בעשר", dict(name="יעל ברק", title="נזילה בברז", visit=("diagnosis", "05.12.2026 10:00"), fee=None)),
    ("משה לוי 050-1234567 סתימה בכיור רחוב הנשיא 3 חיפה", dict(name="משה לוי", phone="050-1234567", address="רחוב הנשיא 3 חיפה", title="סתימה בכיור", visit=None)),
    ('לקוח: רונית אברהם, טלפון 0541234567, בן גוריון 5 חולון, ברז דולף, חלקים 80 ש"ח, שעת עבודה 150 ש"ח ועוד מע"מ, אגיע ביום חמישי בשעה 14:30',
     dict(name="רונית אברהם", phone="0541234567", address="בן גוריון 5 חולון", title="ברז דולף", items=[("part", "חלקים", "80.00"), ("labor", "עבודה", "150.00")], visit=("work", "10.12.2026 14:30"))),
    ('נזילה בברז, הרצל 10, 200 שקל כולל מע"מ, אבוא מחר בעשר', dict(address="הרצל 10", title="נזילה בברז", items=[], visit=None, q='הסכומים כוללים מע"מ. מה הסכומים לפני מע"מ?')),
    ("נזילה בברז ברחוב ז'בוטינסקי 3 רמת גן. אבחון ב-5/12 בשעה 9:00", dict(address="רחוב ז'בוטינסקי 3 רמת גן", title="נזילה בברז", visit=("diagnosis", "05.12.2026 09:00"))),
    ("דני כהן, דוד חם לא עובד, ברחוב העצמאות 7 בנתניה. התקנה 300 שקל, דוד 900 שקל. מחרתיים בשמונה בבוקר",
     dict(name="דני כהן", address="רחוב העצמאות 7 נתניה", title="דוד חם לא עובד", items=[("labor", "התקנה", "300.00"), ("part", "דוד", "900.00")], visit=("work", "06.12.2026 08:00"))),
    ('אבי לוי, ירושלים, ניאגרה נזילה, 120 ש"ח', dict(name="אבי לוי", address="ירושלים", title="ניאגרה נזילה", items=[("labor", "עבודה", "120.00")], visit=None)),  # prices, no time: no question
    ("נועה, סתימה בכיור במטבח, 052-7654321", dict(name="נועה", phone="052-7654321", address=None, title="סתימה בכיור במטבח", items=[], visit=None)),
    ("שרה מזרחי מבקשת להחליף ברז במקלחת, כפר סבא, אצלה בבית, 250 שקל לברז, 100 שקל לעבודה, ביום ראשון בארבע",
     dict(name="שרה מזרחי", address="כפר סבא", title="להחליף ברז במקלחת", items=[("part", "ברז", "250.00"), ("labor", "עבודה", "100.00")], visit=("work", "06.12.2026 16:00"))),
    ("דנה כהן, נזילה <b>בכיור</b> הרצל 10", dict(name="דנה כהן", address="הרצל 10", title="נזילה בכיור")),  # HTML stays text
    ("דנה כהן, נזילה, אבוא מחר", dict(name="דנה כהן", title="נזילה", visit=None, q="באיזו שעה?")),
    ("אבוא מחר בעשר", dict(ask=ASK)),  # a time, no price, no "אבחון": ONE question
    ("נזילה בברז, ביום חמישי בעשר", dict(ask=ASK)),
    ("נזילה בברז, ביום חמישי בעשר, ביקור עבודה", dict(title="נזילה בברז", visit=("work", "10.12.2026 10:00"), items=[])),  # the answer to the question
    ('ניאגרה 50 ש"ח', dict(title="ניאגרה", items=[("part", "ניאגרה", "50.00")], visit=None)),
    ("הרצל 10", dict(address="הרצל 10", title=None, name=None, q="מה הבעיה?")),  # the address is never the problem
    ("הרצלייה", dict(address="הרצלייה", title=None)),
    ('אחמד חסן, פיצוץ בצינור, יפו 12, בלי אבחון, אבוא מחר בתשע, 400 שקל', dict(name="אחמד חסן", address="יפו 12", title="פיצוץ בצינור", items=[("labor", "עבודה", "400.00")], visit=("work", "05.12.2026 09:00"))),
    ("דנה כהן, נזילה, הרצל 10, אבוא לאבחן ביום חמישי", dict(visit=None, q="באיזו שעה?")),
    ('לקוחה: מיכל פרץ, כיור סתום ברחוב הגפן 7 חיפה, מאה וחמישים שקל, יתבצע 12.12 בשעה 8:30', dict(name="מיכל פרץ", address="רחוב הגפן 7 חיפה", items=[("labor", "עבודה", "150.00")], visit=("work", "12.12.2026 08:30"))),
    ("הרצל 10 חיפה רחוב הגפן קומה שלישית דירה ארבע", dict(title=None, q="מה הבעיה?")),  # floor and apartment belong to the address
    ("שם הלקוחה מירב כתובת הגפן 5 רעננה טלפון 0521234567 תקלה בדוד", dict(name="מירב", phone="0521234567", address="הגפן 5 רעננה", title="תקלה בדוד")),  # the owner's labels
    ("מירב מרעננה, הדוד לא מחמם", dict(name="מירב", address="רעננה", title="הדוד לא מחמם")),  # "<name> מ<city>": the city is not part of the name
    ("אלדד, דוד לא מחמם, נקבע אבחון ל-8 בדצמבר בשעה 10", dict(name="אלדד", title="דוד לא מחמם", visit=("diagnosis", "08.12.2026 10:00"), q=None)),  # "<day> ב<month>"
    ("דני רגב הנשיא 3 חיפה סתימה בביוב נדרשת פגישת אבחון", dict(name="דני רגב", address="הנשיא 3 חיפה", title="סתימה בביוב", q="מתי לקבוע את האבחון?")),
]


@pytest.mark.parametrize("text,want", BANK, ids=[f"bank{i:02d}" for i in range(len(BANK))])
def test_phrasing_bank(text, want):
    out = got(text)
    for k, v in want.items():
        assert out.get(k) == v, f"{k}: {out.get(k)!r} != {v!r}\n{out}"


def test_bank_has_at_least_twenty_phrasings():
    assert len(BANK) >= 20


def test_empty_and_odd_input_never_crash():
    for t in ["", "   ", "\n\n", "50", "₪₪₪", "5.12.2026", "ב-50", "אפס חמש", "<script>alert(1)</script>", "שלוש מאות חמישים וחמש מיליון שקל", "00000000000000000000"]:
        r = run(t)
        assert r["engine"] == "mock"


def test_input_is_bounded_no_redos():
    for t in ["ב " * 1000, "1" * 2000, "דנה " * 500, "5." * 1000, "\n".join(["ניאגרה 50 ש\"ח"] * 100), "אפס " * 700, ("הרצל " * 20 + "\n") * 80, "מאה " * 600]:
        t0 = time.perf_counter()
        run(t[:5000])
        assert time.perf_counter() - t0 < 2, t[:20]
