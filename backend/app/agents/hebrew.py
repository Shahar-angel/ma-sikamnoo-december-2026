"""Understanding spoken Hebrew for the mock engine: numbers, money, phone numbers, times, delays. Pure functions, no I/O.
Rule for all of them: what is not understood for certain comes back as None (the caller asks ONE question); nothing is guessed."""
import re
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

# ---- tokens ----
TOK = re.compile(r"[0-9]+(?:[.,:][0-9]+)*|[֐-׿]+(?:[\"״'׳][֐-׿]+)*|₪|[^\s\w]")


def tokens(text: str) -> list[str]:
    return ['מע"מ' if t == "מעמ" else t.replace("״", '"') for t in TOK.findall(text)]  # M8: typed without the mark


# ---- number words ----
W: dict[str, tuple[str, int]] = {}
for _v, _ws in enumerate(["אחד אחת", "שניים שתיים שתים שנים שני שתי", "שלושה שלוש שלושת", "ארבעה ארבע ארבעת", "חמישה חמש חמשת", "שישה שש ששת",
                          "שבעה שבע שבעת", "שמונה שמונת", "תשעה תשע תשעת"], 1):
    W.update({w: ("u", _v) for w in _ws.split()})
W.update({w: ("ten", 10) for w in "עשר עשרה עשרת".split()})
W.update({w: ("t", v) for v, w in zip(range(20, 100, 10), "עשרים שלושים ארבעים חמישים שישים שבעים שמונים תשעים".split())})
W.update({"מאה": ("h", 100), "מאתיים": ("h", 200), "מאות": ("hm", 0), "אלף": ("k", 0), "אלפיים": ("k2", 0), "אלפים": ("km", 0)})
DIGIT_WORDS = {"אפס": 0, "אחת": 1, "אחד": 1, "שתיים": 2, "שתים": 2, "שניים": 2, "שנים": 2, "שלוש": 3, "שלושה": 3, "ארבע": 4, "ארבעה": 4, "חמש": 5, "חמישה": 5,
               "שש": 6, "שישה": 6, "שבע": 7, "שבעה": 7, "שמונה": 8, "תשע": 9, "תשעה": 9}


def norm(tok: str) -> str:
    """A number word without the joining vav ("וחמישים" -> "חמישים"), or without "ל" before a round number ("למאתיים", not "לשני": February)."""
    return tok[1:] if tok[1:] in W and (tok[0] == "ו" or tok[0] == "ל" and W[tok[1:]][0] not in ("u", "ten")) else tok


def number(words: list[str]) -> int | None:
    """The value of a run of number words, or None when it is not one number ("מאה חמישים" = 150, "חמישים מאה" = None)."""
    total = group = 0
    rank, unit, thousands = 4, None, False  # a component must rank below the previous one: hundreds 3, tens 2, units 1
    for w in words:
        kind, v = W.get(w, (None, 0))
        was_unit, unit = unit, None
        if kind == "u" and rank > 1:
            group, rank, unit = group + v, 1, v
        elif kind == "ten" and was_unit and (group - was_unit) % 100 == 0 and group % 100 == was_unit:  # "שתים עשרה" = 12
            group, rank = group + 10, 0
        elif kind == "ten" and rank > 2 and not was_unit:
            group, rank = group + 10, 0
        elif kind == "t" and rank > 2:
            group, rank = group + v, 2
        elif kind == "h" and rank > 3:
            group, rank = group + v, 3
        elif kind == "hm" and was_unit and was_unit >= 3 and group == was_unit:  # "שלוש מאות"
            group, rank = was_unit * 100, 3
        elif kind in ("k", "k2", "km") and not thousands and (kind != "km" or group) and (kind != "k2" or not group):
            total, group, rank, thousands = total + (2000 if kind == "k2" else (group or 1) * 1000), 0, 4, True
        else:
            return None
    return total + group if words else None


def digits_value(tok: str) -> Decimal | None:
    """"1,500" and "100.50" are numbers; "100,50" and "10:30" are not (unclear)."""
    if re.fullmatch(r"[0-9]{1,3}(,[0-9]{3})+(\.[0-9]{1,2})?|[0-9]+(\.[0-9]{1,2})?", tok):
        return Decimal(tok.replace(",", ""))
    return None


# ---- money ----
CURRENCY = {"שקל", "שקלים", 'ש"ח', "שח", "₪"}
MAX_AMOUNT = Decimal(10_000_000)


def _to_round(toks: list[str], i: int) -> bool:
    """"לשלוש מאות", "לארבעה אלפים": the "ל" of "to" on the digit of a round number."""
    t = toks[i]
    return t[:1] == "ל" and t[1:] in W and i + 1 < len(toks) and W.get(norm(toks[i + 1]), ("",))[0] in ("hm", "km")


def amounts(toks: list[str]) -> list[dict]:
    """Every number in the tokens: {value: Decimal | None (written but not understood), start, end (token indexes), currency: bool}."""
    out, i = [], 0
    while i < len(toks):
        t = toks[i]
        if t[0].isdigit() and ":" not in t:
            j, v = i + 1, digits_value(t)
        elif norm(t) in W or _to_round(toks, i):
            j = i + 1
            while j < len(toks) and norm(toks[j]) in W:
                j += 1
            n = number([norm(t[1:] if _to_round(toks, i) else t), *(norm(x) for x in toks[i + 1:j])])
            v = None if n is None else Decimal(n)
        else:
            i += 1
            continue
        cur = (j < len(toks) and toks[j] in CURRENCY) or (i > 0 and toks[i - 1] == "₪")
        out.append({"value": v if v is not None and v <= MAX_AMOUNT else None, "start": i, "end": j, "currency": cur})
        i = j
    return out


def last_amount(toks: list[str]) -> Decimal | None:
    """The LAST understood amount: after a self-correction ("מאה, לא רגע, מאה וחמישים") the value said last stands."""
    return next((a["value"] for a in reversed(amounts(toks)) if a["value"] is not None), None)


def vat(toks: list[str]) -> str | None:
    """"add" (ועוד/פלוס/בתוספת מע"מ), "none" (בלי/ללא/פטור), "included" (כולל מע"מ), or None when VAT is not mentioned."""
    for i, t in enumerate(toks):
        if t == 'מע"מ':
            prev = toks[i - 1] if i else ""
            if prev == "כולל":
                return "included"
            if prev in ("בלי", "ללא", "פטור"):
                return "none"
            if prev in ("ועוד", "פלוס", "+", "בתוספת", "לפני", "עוד") or (i > 1 and toks[i - 2] == "ו" and prev == "עוד"):
                return "add"
    return None


# ---- phone numbers ----
def phone_from_speech(toks: list[str]) -> str | None:
    """A run of spoken or written digits that is a whole Israeli number -> "050-1234567" / "02-1234567"; a partial one ("אפס חמש אפס…") -> None."""
    toks = ["אפס" if t == "לאפס" else t for t in toks]  # "ל-052…" spoken: the prefix is not part of the digit
    best, i = None, 0
    while i < len(toks):
        if toks[i] in DIGIT_WORDS or toks[i].isascii() and toks[i].isdigit():
            run, j = "", i
            while j < len(toks) and (toks[j] in DIGIT_WORDS or toks[j].isascii() and toks[j].isdigit() or toks[j] in ("-", ",")):
                run += "" if toks[j] in ("-", ",") else str(DIGIT_WORDS[toks[j]]) if toks[j] in DIGIT_WORDS else toks[j]
                j += 1
            if re.fullmatch(r"0[0-9]{8,9}", run):
                cut = 3 if run.startswith("05") or len(run) == 10 else 2
                best = f"{run[:cut]}-{run[cut:]}"  # the LAST complete number wins ("0501234567 לא רגע 0521234567"; wiki/decisions 2026-12-06)
            i = j
        else:
            i += 1
    return best or _phone_in_groups(toks)


def _phone_groups(toks: list[str]):
    """Runs of a number dictated in pairs and hundreds -> the digits of each. Words join only with "ו": "שלוש מאות עשרים ואחת" is 300, 21."""
    run, i = "", 0
    while i < len(toks):
        t = toks[i]
        words = [norm(x) for x in toks[i:i + 2]]
        kind, v = W.get(words[0], (None, 0))
        n = None
        if t in ("אפס", "ואפס"):
            n, j = "0", i + 1
        elif t.isascii() and t.isdigit():
            n, j = t, i + 1
        elif kind:
            j = i + 1
            if len(words) == 2 and W.get(words[1], (None,))[0] in ("hm", "ten") and kind == "u":
                j += 1
            while j < len(toks) and toks[j].startswith("ו") and norm(toks[j]) in W and number([norm(x) for x in toks[i:j + 1]]) is not None:
                j += 1
            value = number([norm(x) for x in toks[i:j]])
            n = None if value is None else str(value)
        if n is None:
            if t not in ("-", ","):
                yield run
                run = ""
            i += 1
        else:
            run, i = run + n, j
    yield run


def _phone_in_groups(toks: list[str]) -> str | None:
    best = None
    for run in _phone_groups(toks):
        if re.fullmatch(r"0[0-9]{8,9}", run):
            cut = 3 if run.startswith("05") or len(run) == 10 else 2
            best = f"{run[:cut]}-{run[cut:]}"
    return best


# ---- Israel time: the one place that knows the zone (tzdata is in requirements: Windows and slim images have no system zone files) ----
IL = ZoneInfo("Asia/Jerusalem")


def to_local(utc: datetime) -> datetime:
    return utc.astimezone(IL).replace(tzinfo=None)


def from_local(local: datetime) -> datetime | None:
    """Israel wall time -> UTC; None for a time that does not exist (the hour that is skipped when the clocks go forward). The repeated hour in autumn is the first (summer) one."""
    utc = local.replace(tzinfo=IL, fold=0).astimezone(timezone.utc)
    return utc if to_local(utc) == local else None


# ---- times ----
WEEKDAYS = {"ראשון": 6, "שני": 0, "שלישי": 1, "רביעי": 2, "חמישי": 3, "שישי": 4, "שבת": 5}
HOUR_QUESTION = "באיזו שעה?"
DAY_QUESTION = "באיזה יום?"


def _hour_run(toks: list[str], i: int, first: str) -> tuple[int | None, int]:
    """The number words starting at toks[i] (whose text is `first`) -> (value, next index)."""
    words, j = [first], i + 1
    while j < len(toks) and norm(toks[j]) in W:
        words.append(norm(toks[j]))
        j += 1
    while len(words) > 1 and not 0 < (number(words) or 0) <= 23:  # "עשר וארבעים דקות": the hour is "עשר", the rest is minutes
        words.pop()
        j -= 1
    return number(words), j


def day_half(toks: list[str]) -> tuple[bool, bool]:
    """(said morning, said afternoon or evening)."""
    pm = any(t in ("בערב", 'אחה"צ') for t in toks) or "הצהריים" in toks and ("אחר" in toks or "אחרי" in toks)
    return "בבוקר" in toks, pm


def find_time(toks: list[str], skip: frozenset | set = frozenset()) -> tuple[int, int] | str | None:
    """None: no time in the text. A question string: there is one but it is not clear. Else (hour, minute) on a 24h clock.
    `skip`: token indexes that are a date ("ב-20 בדצמבר", "בעשרים לחודש"): the day number is never an hour."""
    am, pm = day_half(toks)
    night = "בלילה" in toks or "לפנות" in toks and "בוקר" in toks
    for i, t in enumerate(toks):
        h = m = None
        j = i + 1
        if i in skip:
            continue
        if re.fullmatch(r"[0-9]{1,2}:[0-9]{2}", t):
            h, m = map(int, t.split(":"))
            clock = True
        else:
            clock = False
            if t == "בין" and i + 1 < len(toks) and (norm(toks[i + 1]) in W or toks[i + 1].isdigit()):  # a range takes its start
                h = int(toks[i + 1]) if toks[i + 1].isdigit() else _hour_run(toks, i + 1, norm(toks[i + 1]))[0]
                if h is not None and h <= 23:
                    return (h + 12 if h < 12 and (pm or not am and h <= 6) else h), 0
            if t in ("רבע", "ברבע") and i + 1 < len(toks) and toks[i + 1].startswith("ל") and toks[i + 1][1:] in W:  # "רבע לעשר"
                h, j = _hour_run(toks, i + 1, toks[i + 1][1:])
                if h is None:
                    return HOUR_QUESTION
                h = (h - 1) or 12
                return (h + 12 if h < 12 and (pm or not am and h <= 6) else h), 45
            if t.startswith("ב") and t[1:] in W:
                h, j = _hour_run(toks, i, t[1:])
            elif t in ("בשעה", "שעה") and i + 1 < len(toks) and (norm(toks[i + 1]) in W or toks[i + 1].isdigit()):
                if toks[i + 1].isdigit():
                    h, j = int(toks[i + 1]), i + 2
                else:
                    h, j = _hour_run(toks, i + 1, norm(toks[i + 1]))
            elif t == "ב" and i + 1 < len(toks) and toks[i + 1].isdigit() or t == "ב" and i + 2 < len(toks) and toks[i + 1] == "-" and toks[i + 2].isdigit():
                k = i + 1 + (toks[i + 1] == "-")
                h, j = int(toks[k]), k + 1
            else:
                continue
            if h is None:
                return HOUR_QUESTION
            if j < len(toks) and toks[j] in ("דקות", "דקה", "שעות", "שעה", "שעתיים"):
                continue  # a length of time, not a time of day
            m = 0
            if j < len(toks) and toks[j] == "וחצי":
                m = 30
            elif j < len(toks) and toks[j] == "ורבע":
                m = 15
            elif j < len(toks) and toks[j].startswith("ו"):
                k = j
                words = [norm(toks[k])] if norm(toks[k]) in W else []
                while words and k + 1 < len(toks) and norm(toks[k + 1]) in W:
                    k += 1
                    words.append(norm(toks[k]))
                if words and k + 1 < len(toks) and toks[k + 1] in ("דקות", "דקה"):
                    m = number(words)
                    if m is None or m > 59:
                        return HOUR_QUESTION
                elif words:
                    return HOUR_QUESTION  # "בעשר ועשרים": a trailing number that is not minutes
        if not 0 <= h <= 23 or m is None or not 0 <= m <= 59:
            return HOUR_QUESTION
        if clock or h >= 13 or h == 0:
            return h, m
        if night:  # "שלוש בלילה" is 03:00, "אחת עשרה בלילה" 23:00
            return (h + 12 if 7 <= h < 12 else h), m
        if h == 7 and not (am or pm):
            return "בשבע בבוקר או בערב?"
        if pm and h < 12 or (not am and not pm and h <= 6):
            h += 12
        return h, m
    return (12, 0) if {"בצהריים", "בצהרים"} & set(toks) else None  # "ביום ראשון בצהריים"


MONTHS = {"ינואר": 1, "פברואר": 2, "מרץ": 3, "מרס": 3, "אפריל": 4, "מאי": 5, "יוני": 6, "יולי": 7, "אוגוסט": 8, "ספטמבר": 9, "אוקטובר": 10, "נובמבר": 11, "דצמבר": 12}
LETTER_DAY = {"א": 6, "ב": 0, "ג": 1, "ד": 2, "ה": 3, "ו": 4}  # "יום ג'"
BARE_DAY = {k: v for k, v in WEEKDAYS.items() if k != "שני"}  # "בשלישי"; "בשני" is also "ב" + the number two


def _month(t: str) -> int | None:
    return MONTHS.get(t) or (MONTHS.get(t[1:]) if t[:1] in "בל" else None)


def _day_number(toks: list[str], i: int) -> tuple[int, int] | None:
    """A day of the month at toks[i] ("20", "ב-20", "ה-20", "בעשרים", "העשרים ושניים") -> (value 1..31, next index), else None."""
    if toks[i] in ("ב", "ה", "ל") and i + 1 < len(toks):
        i += 2 if toks[i + 1] == "-" else 1
    if i >= len(toks):
        return None
    if toks[i].isascii() and toks[i].isdigit():
        return (int(toks[i]), i + 1) if 1 <= int(toks[i]) <= 31 else None
    words, j = [], i
    while j < len(toks) and (norm(toks[j]) in W or (j == i and toks[j][:1] in "בהל" and toks[j][1:] in W)):
        n = norm(toks[j])  # "לשלושים": norm already drops the "ל"
        words.append(n if n in W else n[1:])
        j += 1
    while words and not 1 <= (number(words) or 0) <= 31:
        words.pop(); j -= 1
    return (number(words), j) if words else None


ORDINALS = {w: v for v, w in enumerate("ראשון שני שלישי רביעי חמישי שישי שביעי שמיני תשיעי עשירי".split(), 1)}


def _ordinal(t: str) -> tuple[str, int] | None:
    """("ה", 10) for "העשירי"; the prefix is "" when there is none."""
    for p in ("", "וה", "ה", "ב", "ל", "ו"):
        if t.startswith(p) and t[len(p):] in ORDINALS:
            return p, ORDINALS[t[len(p):]]
    return None


def _month_said(toks: list[str], k: int) -> tuple[int | None, int]:
    """The month named at toks[k] -> (1..12, next index) or (None, k): "בינואר", "לראשון", "לאחד עשר", "ל-1", and "לחודש ינואר" / "בחודש 1"."""
    if k >= len(toks):
        return None, k
    t = toks[k]
    if t in ("לחודש", "בחודש"):
        k += 1
        if k >= len(toks):
            return None, k - 1
        n = toks[k]
        if _month(n) or MONTHS.get(n):
            return _month(n), k + 1
        v = ORDINALS.get(n.removeprefix("ה")) or (int(n) if n.isdigit() and 1 <= int(n) <= 12 else None)
        return (v, k + 1) if v else (None, k - 1)
    if _month(t):
        return _month(t), k + 1
    if t == "ל" and k + 2 < len(toks) and toks[k + 1] == "-" and toks[k + 2].isdigit() and 1 <= int(toks[k + 2]) <= 12:
        return int(toks[k + 2]), k + 3
    if t.startswith("ל"):
        if toks[k + 1:k + 2] == ["עשר"] and t[1:] in ("אחד", "שנים", "שניים"):  # "לאחת עשרה" (feminine) is an hour, not November
            return 11 if t[1:] == "אחד" else 12, k + 2
        if t[1:] in ORDINALS:
            return ORDINALS[t[1:]], k + 1
    return None, k


def _year_said(toks: list[str], k: int) -> tuple[int | None, int]:
    """The year at toks[k], in digits or words ("אלפיים עשרים ושבע") -> (year, next index) or (None, k)."""
    if k < len(toks) and toks[k] == "בשנת":
        k += 1
    if k < len(toks) and re.fullmatch(r"20[0-9]{2}", toks[k]):
        return int(toks[k]), k + 1
    if k < len(toks) and toks[k] == "אלפיים":
        j = k + 1
        while j < len(toks) and norm(toks[j]) in W and number([norm(x) for x in toks[k:j + 1]]) is not None:
            j += 1
        y = number([norm(x) for x in toks[k:j]])
        if y and 2000 <= y <= 2099:
            return y, j
    return None, k


def explicit_dates(toks: list[str]) -> list[tuple[int, int | None, int | None, set[int], bool]]:
    """Every day of the month said in the tokens: (day, month or None, year or None, the token indexes, firm). Months are said by name or as
    ordinals ("העשירי לראשון" = 10.1). `firm` = certainly a date; a soft one ("ה-10", "עשירי") only confirms a date someone else read."""
    out, i = [], 0
    while i < len(toks):
        t = toks[i]
        prev = toks[i - 1] if i else ""
        joined, width = t, 1
        if t.isdigit() and i + 2 < len(toks) and toks[i + 1] in ("/", "-") and toks[i + 2].isdigit():  # "20/12" arrives as three tokens
            sep, full = toks[i + 1], toks[i + 3:i + 4] == [toks[i + 1]] and i + 4 < len(toks) and toks[i + 4].isdigit()
            if full:
                joined, width = f"{t}.{toks[i + 2]}.{toks[i + 4]}", 5
            elif sep == "/" or len(toks[i + 2]) == 2 and toks[i + 2][0] == "0":  # "10-12 אנשים" is not a date
                joined, width = f"{t}.{toks[i + 2]}", 3
        m = re.fullmatch(r"([0-9]{1,2})[./]([0-9]{1,2})(?:[./]([0-9]{2,4}))?", joined)
        if m and 1 <= int(m[1]) <= 31 and 1 <= int(m[2]) <= 12:
            y = int(m[3]) + (2000 if len(m[3]) <= 2 else 0) if m[3] else None
            out.append((int(m[1]), int(m[2]), y, set(range(i, i + width)), True))
            i += width
            continue
        o = _ordinal(t)
        weekday = prev in ("יום", "ביום", "ליום")
        if o and not weekday:
            d, j, marked, word = o[1], i + 1, o[0] in ("ה", "וה", "ב", "ל"), "ordinal"
        else:
            r = None if weekday or prev in ("-",) and i > 1 and toks[i - 2] in ("ב", "ה", "ל") or prev in ("ה",) else _day_number(toks, i)
            if not r:
                i += 1
                continue
            d, j = r
            head = toks[i + (2 if toks[i + 1:i + 2] == ["-"] else 1)] if t in ("ב", "ה", "ל") and i + 1 < len(toks) else t
            marked, word = t == "ה" or head.startswith("ה") and head not in W, head
        mo, k = _month_said(toks, j)
        if mo and word in ("אחד", "אחת"):  # "אחד לשני" is "each other"
            mo, k = None, j
        monthly = mo is None and j < len(toks) and toks[j] in ("לחודש", "בחודש")
        if monthly:
            k = j + 1
        after_day = prev in ("בתאריך", "תאריך") or i > 1 and toks[i - 2] in ("יום", "ביום", "ליום") and prev in WEEKDAYS and marked
        firm = bool(mo) or monthly or after_day or word == "ordinal" and d >= 7 and marked
        if not mo and not monthly and t[:1] == "ל" and t[1:] in BARE_DAY:  # "לחמישי": the weekday, not the 5th
            i += 1
            continue
        if firm or marked or word == "ordinal" and d >= 7:
            y, end = _year_said(toks, k) if mo else (None, k)
            end = end if y else k
            out.append((d, mo, y, set(range(i, end)), firm))
            i = end
            continue
        i += 1
    return out


def _coming_day(d: int, today: date) -> date | None:
    """The coming d-th of a month: this month if still ahead, else the next month that has such a day."""
    for add in (0, 1, 2):
        yy, mm = divmod(today.year * 12 + today.month - 1 + add, 12)
        try:
            c = date(yy, mm + 1, d)
        except ValueError:
            continue
        if c >= today:
            return c
    return None


def find_date(toks: list[str], local_now: datetime) -> tuple[date | None, set[int]]:
    """The calendar day said in the text and the token indexes it uses. Understood: מחר / מחרתיים / היום, "עוד יומיים" / "בעוד 3 ימים" / "בעוד שבוע",
    "ביום שלישי" / "יום ג'" / "בשלישי" (the next such day, never today), "20.12" / "20/12", "20 בדצמבר" / "בעשרים בדצמבר" / "ה-20 לדצמבר" and
    "ב-20 לחודש" (the coming 20th). A date that does not exist (31 בנובמבר) is not a date. Nothing is guessed: (None, set())."""
    today = local_now.date()
    for d, mo, y, used, firm in explicit_dates(toks):  # a day number beats a weekday or "היום" said with it
        if firm:
            return (_calendar(d, mo, y, today) if mo else _coming_day(d, today)), used
    for i, t in enumerate(toks):
        if t in ("מחרתיים", "מחר", "היום"):
            return today + timedelta(days=2 if t == "מחרתיים" else 1 if t == "מחר" else 0), {i}
        if t in ("יום", "ביום", "ליום") and i + 1 < len(toks):
            n = toks[i + 1]
            letter = n in LETTER_DAY
            wd = WEEKDAYS.get(n) if n in WEEKDAYS else LETTER_DAY[n] if letter else None
            if wd is not None:
                return today + timedelta(days=(wd - today.weekday()) % 7 or 7), set(range(i, i + (3 if toks[i + 2:i + 3] in (["'"], ["׳"]) else 2) if letter else i + 2))
        if t[:1] in ("ב", "ל") and t[1:] in BARE_DAY and not any(i in x[3] for x in explicit_dates(toks) if x[4]):  # "לחמישי" is Thursday
            return today + timedelta(days=(BARE_DAY[t[1:]] - today.weekday()) % 7 or 7), {i}
        if t in ("עוד", "בעוד") and i + 1 < len(toks):
            n = toks[i + 1]
            if n in ("יומיים", "שבוע", "שבועיים"):
                return today + timedelta(days={"יומיים": 2, "שבוע": 7, "שבועיים": 14}[n]), {i, i + 1}
            r = _day_number(toks, i + 1) if toks[i + 1] not in ("ב", "ה", "ל") else None
            if r and r[1] < len(toks) and toks[r[1]] == "ימים":
                return today + timedelta(days=r[0]), set(range(i, r[1] + 1))
    return None, set()


def _calendar(d: int, mo: int, y: int | None, today: date) -> date | None:
    try:
        c = date(y or today.year, mo, d)
        return date(today.year + 1, mo, d) if y is None and c < today else c
    except ValueError:
        return None


def find_day(toks: list[str], local_now: datetime) -> int | None:
    """Days from today for the day said (see find_date), else None."""
    d, _ = find_date(toks, local_now)
    return None if d is None else (d - local_now.date()).days


def parse_when(text: str, now: datetime) -> tuple[datetime | None, str | None]:
    """(UTC datetime, None), (None, ONE question) when something is missing or unclear, or (None, None) when the text names no moment."""
    toks = tokens(text)
    local_now = to_local(now)
    d, used = find_date(toks, local_now)
    day = None if d is None else (d - local_now.date()).days
    at = find_time(toks, used)
    if isinstance(at, str):
        return None, at
    if day is None and at is None:
        return None, None
    if day is None:
        return None, DAY_QUESTION
    if at is None:
        return None, HOUR_QUESTION
    utc = from_local(datetime.combine(local_now.date() + timedelta(days=day), time(*at)))
    if utc is None or utc <= now:
        return None, "המועד כבר עבר או אינו קיים. מתי?"
    return utc, None


# ---- delays ----
LATE = {"מאחר", "מאחרת", "אאחר", "איחור", "מתאחר", "מתאחרת", "לאחר"}


def bn(tok: str) -> str:
    """A number word without a leading ב or ו."""
    return norm(tok[1:] if tok.startswith("ב") and tok[1:] in W else tok)


def parse_delay(text: str) -> int | None:
    """Minutes of lateness ("אני מאחר ברבע שעה" = 15) or None when no delay is stated."""
    toks = tokens(text)
    if not LATE & set(toks):
        return None
    for i, t in enumerate(toks):
        b = t[1:] if t.startswith("ב") and t not in ("בשעה",) else t
        if b == "רבע" and toks[i + 1:i + 2] == ["שעה"]:
            return 15
        if b == "חצי" and toks[i + 1:i + 2] == ["שעה"]:
            return 30
        if b == "שלושת" and toks[i + 1:i + 3] == ["רבעי", "שעה"]:
            return 45
        if t in ("שעה", "בשעה") and (i + 1 >= len(toks) or not (norm(toks[i + 1]) in W or toks[i + 1].isdigit())) and toks[i - 1:i] != ["רבע"]:
            return 60
        if b == "שעתיים":
            return 120
        if t in ("דקות", "דקה", "שעות") and i:
            j = i - 1
            while j > 0 and bn(toks[j - 1]) in W:
                j -= 1
            first = toks[j]
            n = int(first) if first.isdigit() and j == i - 1 else number([bn(x) for x in toks[j:i]])
            if n is not None and 0 < n <= 720:
                return n * (60 if t == "שעות" else 1)
    return None


# ---- periods (customer history) ----
MAX_RANGE_DAYS = 3660  # 10 years; the history route refuses more
_HE = r"(?<![֐-׿])"
_NHE = r"(?![֐-׿])"
_DATE = r"([0-9]{1,2})[./]([0-9]{1,2})(?:[./]([0-9]{2,4}))?"
RANGE = re.compile(_HE + r"מ-?\s*" + _DATE + r"\s+(?:ו?עד)\s*-?\s*" + _DATE)
YEAR_NUM = re.compile(_HE + r"בשנת\s+(20\d\d)" + _NHE)
LAST_N = re.compile(_HE + r"ב(\S+)\s+(החודשים|השבועות|הימים)\s+האחרונים" + _NHE)
NAMED = [(re.compile(_HE + p + _NHE), k) for p, k in (
    (r"(?:ב)?שנה שעברה", "last_year"), (r"(?:ב)?חודש שעבר", "last_month"), (r"(?:ב)?שבוע שעבר", "last_week"),
    ("השנה", "year"), ("החודש", "month"), ("השבוע", "week"))]
PERIOD_ASK = "לאיזו תקופה? למשל: השנה, החודש, בשנה שעברה או מ-1.3 עד 31.5"


def _add_months(d: date, n: int) -> date:
    y, mo = divmod(d.year * 12 + d.month - 1 + n, 12)
    last = (date(y + (mo + 1) // 12, (mo + 1) % 12 + 1, 1) - timedelta(days=1)).day
    return date(y, mo + 1, min(d.day, last))


def _utc_day(d: date) -> datetime:
    return from_local(datetime.combine(d, time(0, 0)))  # midnight always exists in Israel (the clocks move at 02:00)


def _range(a: date, b: date) -> tuple[datetime, datetime]:
    """Whole local days [a, b) as UTC instants."""
    return _utc_day(a), _utc_day(b)


def period(text: str, now: datetime) -> tuple[tuple[datetime, datetime] | None, str | None, str]:
    """A period named in the text -> (range [from, to) in UTC | None, ONE question | None, the text without the period words).
    "to" is exclusive; a written end date ("עד 31.5") is included, so its range ends at the start of the next day."""
    today = to_local(now).date()
    if m := RANGE.search(text):
        y = lambda s: today.year if s is None else int(s) + (2000 if len(s) <= 2 else 0)
        try:
            a, b = date(y(m[3]), int(m[2]), int(m[1])), date(y(m[6]), int(m[5]), int(m[4])) + timedelta(days=1)
        except (ValueError, OverflowError):
            return None, "התאריכים אינם תקינים. מה הטווח?", text
        if not (2000 <= a.year <= 2099 and b.year <= 2100) or not a < b or (b - a).days > MAX_RANGE_DAYS:
            return None, "הטווח אינו תקין (עד עשר שנים, ומהמוקדם למאוחר). מה הטווח?", text
        return _range(a, b), None, RANGE.sub(" ", text, 1)
    if m := YEAR_NUM.search(text):
        return _range(date(int(m[1]), 1, 1), date(int(m[1]) + 1, 1, 1)), None, YEAR_NUM.sub(" ", text, 1)
    if m := LAST_N.search(text):
        n = int(m[1]) if m[1].isascii() and m[1].isdigit() else number([bn(m[1])])
        unit = m[2]
        if not n or n > (120 if unit == "החודשים" else 520 if unit == "השבועות" else 3660):
            return None, "לא הבנתי כמה זמן אחורה. מה התקופה?", text
        start = _add_months(today, -n) if unit == "החודשים" else today - timedelta(days=n * (7 if unit == "השבועות" else 1))
        return _range(start, today + timedelta(days=1)), None, LAST_N.sub(" ", text, 1)
    wk = today - timedelta(days=(today.weekday() + 1) % 7)  # the week starts on Sunday
    first_of_month = today.replace(day=1)
    spans = {"year": (date(today.year, 1, 1), date(today.year + 1, 1, 1)), "last_year": (date(today.year - 1, 1, 1), date(today.year, 1, 1)),
             "month": (first_of_month, _add_months(first_of_month, 1)), "last_month": (_add_months(first_of_month, -1), first_of_month),
             "week": (wk, wk + timedelta(days=7)), "last_week": (wk - timedelta(days=7), wk)}
    for rx, kind in NAMED:
        if rx.search(text):
            return _range(*spans[kind]), None, rx.sub(" ", text, 1)
    return None, None, text


# ---- customer lookup: the words that are not part of a name, phone or address; prefixes ----
QUERY_STOP = frozenset("""מה מי איך איפה כמה האם יש עם אצל של על את לי לו לה תביא תביאי הבא תבוא תראה תראי הראה הראי תגיד תגידי ספר תספר
קורה המצב מצב הלקוח לקוח הלקוחה לקוחה אני רוצה רוצים לראות פרטים בבקשה נא תמצא תמצאי חפש חפשי תחפש
גביתי שילם שילמה עשיתי סכום היסטוריה היסטוריית העבודות העבודה האחרונה הקודמת בפעם השנה החודש השבוע שעבר שעברה כל בשנה בחודש""".split())


def query_terms(q: str) -> list[str]:
    """The words of a customer question that can name someone: punctuation and filler words removed."""
    out = []
    for w in q.split():
        w = w.strip("?.!,;:()\"")
        if (len(w) >= 2 or w.isdigit()) and w not in QUERY_STOP and w not in out:
            out.append(w)
    return out


def term_variants(t: str) -> list[str]:
    """The word, then the word without a one-letter prefix (ה/ו/ב/ל/מ/ש) or a two-letter one (מה/בה/לה/וה/שה), as long as 3 letters stay."""
    v = [t]
    if len(t) >= 4 and t[0] in "הובלמש":
        v.append(t[1:])
    if len(t) >= 5 and t[:2] in ("מה", "בה", "לה", "וה", "שה"):
        v.append(t[2:])
    return v


# ---- a person said in one breath: "דנה לוי 052-1234567" ----
PERSON_FILLER = {"שם", "השם", "שמי", "שמה", "שמו", "הוא", "היא", "טלפון", "הטלפון", "נייד", "מספר", "איש", "הקשר", "קשר", "נגישות", "לנגישות", "קוראים", "לי", "לה", "לו", "אני",
                 "ו", "של", "ה", "הנייד", "פלאפון", "סלולרי", "טל", "שלום", "היי", "הלו", "בוקר", "טוב", "רק"}


CORRECTION = {("לא", "רגע"), ("רגע", "לא"), ("סליחה",), ("התכוונתי",), ("אופס",)}  # "לא רגע": what comes after replaces what came before


def correction_at(toks: list[str]) -> tuple[int, int] | None:
    """(start, length) of the LAST correction marker in the tokens, else None."""
    for i in range(len(toks) - 1, -1, -1):
        for m in CORRECTION:
            if tuple(toks[i:i + len(m)]) == m:
                return i, len(m)
    return None


def _name_words(toks: list[str]) -> list[str]:
    return [t for t in toks if not (t in DIGIT_WORDS or t[0].isdigit() or t in PERSON_FILLER or not any(c.isalpha() for c in t))]


def person_from_speech(text: str) -> tuple[str | None, str | None]:
    """(name, phone) from a short sentence. The phone is the run of digits (written or said); the name is the words that are left, without the label words.
    A correction ("לא רגע") keeps what follows it when that has name words, else what came before; the marker words are never part of the name. None = not said."""
    toks = tokens(text)
    phone = phone_from_speech(toks)
    cut = correction_at(toks)
    after = toks[cut[0] + cut[1]:] if cut else []
    if cut and after and (after[0] in DIGIT_WORDS or after[0][0].isdigit()):  # "…לא רגע 052…": the phone was corrected, the name stands
        toks, cut = toks[:cut[0]] + after, None
    words = _name_words(after) if cut else []
    if not words:
        words = _name_words(toks[:cut[0]] if cut else toks)
    name = " ".join(words[:4]).strip()
    return (name[:120] or None), phone
