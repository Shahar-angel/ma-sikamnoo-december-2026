"""A fixed bank of 20 made-up messy Hebrew openings in a tradesperson's style (all names and phones are invented).
Each case: text, `raw` = the answer a good model should give (used ONLY by the unit test, with fake answers, to check the runner), `want` = the expected card fields.
The real model is called only by tests/live/eval_opening.py, when the owner runs it. Pass line: 18/20."""
import re
NOW = (2026, 12, 4, 10, 30)  # the "now" the model is given (UTC)
PASS_LINE = 18
E = {"customer_name": None, "customer_phone": None, "address": None, "title": None, "items": [], "vat": "not_said", "visit_kind": None,
     "visit_local_datetime": None, "diagnosis_fee": None, "internal_note": None, "unsure": []}
I = lambda k, d, a: {"kind": k, "description": d, "amount": a}  # noqa: E741
W = lambda k, d, a: (k, d, a)


def case(text, raw, **want):
    return {"text": text, "raw": {**E, **raw}, "want": want}


BANK = [
    case("רונית לוי גרה בהזית 7 הוד השרון הברז במטבח דולף", dict(customer_name="רונית לוי", address="הזית 7 הוד השרון", title="ברז דולף במטבח"),
         name="רונית לוי", address="הזית 7 הוד השרון"),  # an address without a label
    case("מטלה החלפת דוד שמש אצל אורי בהרצל 12 נתניה", dict(customer_name="אורי", address="הרצל 12 נתניה", title="החלפת דוד שמש"),
         name="אורי", address="הרצל 12 נתניה", items=[]),  # "מטלה" is the job, never an item
    case("שרה אדלר סתימה בביוב לא לשכוח מברגה ופלס", dict(customer_name="שרה אדלר", title="סתימה בביוב", internal_note="לא לשכוח מברגה ופלס"),
         name="שרה אדלר", internal_note="לא לשכוח מברגה ופלס"),
    case("בני, תקלה בלוח חשמל, להביא סולם, טלפון אפס חמש ארבע שלוש שתיים אחד אפס תשע שמונה שבע", dict(customer_name="בני", title="תקלה בלוח חשמל", customer_phone="0543210987", internal_note="להביא סולם"),
         name="בני", phone="054-3210987", internal_note="להביא סולם"),
    case("הילה כץ 052 765 4321 הדוד לא מחמם", dict(customer_name="הילה כץ", customer_phone="052 765 4321", title="הדוד לא מחמם"),
         name="הילה כץ", phone="052-7654321"),
    case("דנה מרחובות 050 לא רגע 053 1112233 נזילה בכיור", dict(customer_name="דנה", address="רחובות", customer_phone="053 1112233", title="נזילה בכיור"),
         name="דנה", phone="053-1112233", address="רחובות"),  # self-correction of the phone
    case("איתי, מנעול דלת, חלק מאה ועשרים, עבודה מאתיים ועוד מעמ", dict(customer_name="איתי", title="מנעול דלת", vat="plus_vat", items=[I("part", "חלק", "120"), I("labor", "עבודה", "200")]),
         name="איתי", items=[W("part", "חלק", "120.00"), W("labor", "עבודה", "200.00")], vat=True),
    case("גלית פרידמן צביעת חדר מחיר 1500 בלי מעמ", dict(customer_name="גלית פרידמן", title="צביעת חדר", vat="no_vat", items=[I("labor", "צביעה", "1500")]),
         name="גלית פרידמן", items=[W("labor", "צביעה", "1500.00")], vat=False),
    case("מוטי הגפן 3 חיפה, תיקון גג, אבוא ב-8 בדצמבר בשעה 10 לעבודה", dict(customer_name="מוטי", address="הגפן 3 חיפה", title="תיקון גג", visit_kind="work", visit_local_datetime="2026-12-08T10:00"),
         name="מוטי", address="הגפן 3 חיפה", visit=("work", "08.12.2026 10:00")),
    case("אסתר שפירא, החלפת ניאגרה, חלק 350 ש\"ח", dict(customer_name="אסתר שפירא", title="החלפת ניאגרה", items=[I("part", "ניאגרה", "350")]),
         name="אסתר שפירא", visit=None),  # no visit date
    case("יובל כהן צריך להחליף מפסק בחדר שינה, מפסק 45 ו-150 על ההתקנה", dict(customer_name="יובל כהן", title="החלפת מפסק בחדר שינה", items=[I("part", "מפסק", "45"), I("labor", "התקנה", "150")]),
         name="יובל כהן", items=[W("part", "מפסק", "45.00"), W("labor", "התקנה", "150.00")]),
    case("נועם אצלו בבן יהודה 20 תל אביב עבודה לתקן את המזגן", dict(customer_name="נועם", address="בן יהודה 20 תל אביב", title="תיקון מזגן"),
         name="נועם", address="בן יהודה 20 תל אביב", items=[]),
    case("ליאור משימה לפרק ארון מטבח ולהביא מקדחה קטנה", dict(customer_name="ליאור", title="פירוק ארון מטבח", internal_note="להביא מקדחה קטנה"),
         name="ליאור", items=[], internal_note="להביא מקדחה קטנה"),
    case("שירה אומרת 054 12 34 567 אה לא סליחה 054 12 34 568, גג דולף ברעננה", dict(customer_name="שירה", customer_phone="054 12 34 568", address="רעננה", title="גג דולף"),
         name="שירה", phone="054-1234568", address="רעננה"),
    case("אבי רוצה אבחון מחר בתשע על בעיה בחשמל, אבחון 200", dict(customer_name="אבי", title="בעיה בחשמל", visit_kind="diagnosis", visit_local_datetime="2026-12-05T09:00", diagnosis_fee="200"),
         name="אבי", visit=("diagnosis", "05.12.2026 09:00"), fee="200.00"),
    case("עמית ללא אבחון תיקון ברז, ארבע מאות שקל, מחר בעשר", dict(customer_name="עמית", title="תיקון ברז", visit_kind="work", visit_local_datetime="2026-12-05T10:00", items=[I("labor", "תיקון", "400")]),
         name="עמית", visit=("work", "05.12.2026 10:00"), items=[W("labor", "תיקון", "400.00")]),
    case("מיכל ברק ממודיעין, שלוש מאות שקל על הבדיקה, לא לשכוח לצלם את הדוד", dict(customer_name="מיכל ברק", address="מודיעין", items=[I("other", "בדיקה", "300")], internal_note="לא לשכוח לצלם את הדוד"),
         name="מיכל ברק", address="מודיעין", internal_note="לצלם", items=[W("other", "בדיקה", "300.00")]),
    case("טל, ס... סתימה, שנקבע ל-9 בדצמבר, רק בשעה 14", dict(customer_name="טל", title="סתימה", visit_kind="work", visit_local_datetime="2026-12-09T14:00"),
         name="טל", visit=("work", "09.12.2026 14:00")),
    case("רחל, החלפת שקע בסלון, שקע 30 והתקנה 120 כולל מעמ", dict(customer_name="רחל", title="החלפת שקע בסלון", vat="included", items=[I("part", "שקע", "30"), I("labor", "התקנה", "120")]),
         name="רחל", items=[]),  # prices include VAT: dropped, the card asks
    case("גיל מפתח תקווה, החלפת ברז במקלחת, ברז 90 שקל, בלי תאריך עדיין", dict(customer_name="גיל", address="פתח תקווה", title="החלפת ברז במקלחת", items=[I("part", "ברז", "90")]),
         name="גיל", address="פתח תקווה", items=[W("part", "ברז", "90.00")], visit=None),
]
assert len(BANK) == 20


def _n(v):
    """Address/name wording: drop "רחוב", a leading ב/מ, punctuation and extra spaces."""
    v = re.sub(r"[,.\-]", " ", str(v or "")).replace("רחוב", " ")
    return " ".join(w[1:] if len(w) > 2 and w[0] in "במ" and not w[1:].isdigit() else w for w in v.split())


def grade(got: dict, want: dict) -> list[str]:
    """The fields that differ, judged as a person would: an item is right when its amount is (wording and kind vary);
    an address or a name when the words match after dropping "רחוב" and a leading ב/מ; the internal note by substring."""
    bad = []
    for k, v in want.items():
        g = got.get(k)
        if k == "internal_note":
            ok = bool(g) and v in g
        elif k == "items":
            ok = sorted(a for _, _, a in g or []) == sorted(a for _, _, a in v)
        elif k in ("address", "name"):
            ok = set(_n(g).split()) == set(_n(v).split())
        else:
            ok = g == v
        if not ok:
            bad.append(f"{k}: got {g!r} want {v!r}")
    return bad
