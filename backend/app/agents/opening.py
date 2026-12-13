"""The opening sentence of a job (typed or spoken, free sentence or lines): name, phone, address, problem, priced items, VAT and the visit.
Rule-based and linear (every loop is bounded by the token count; no regex here backtracks). Nothing is invented: a field that was not said is None/empty.
Pure functions, no I/O. The real model replaces this later; the output shape stays."""
import re
from datetime import date, datetime, time, timedelta

from app.agents import hebrew as H

LINES, TOKS = 60, 1500  # the caps behind "no ReDoS": the input is cut, never scanned twice per token
VAT_ASK = 'הסכומים כוללים מע"מ. מה הסכומים לפני מע"מ?'
KIND_ASK = "ביקור אבחון או מועד העבודה?"
SEP = {",", ";", ".", "…", "!", "?", ":"}
VAT_JOIN = {"ועוד", "עוד", "פלוס", "+", "בתוספת", "כולל", "לפני", "בלי", "ללא", "פטור", "ו"}
VERBS = {"יתבצע", "יבוצע", "אבוא", "אגיע", "נקבע", "נקבעה", "נגיע", "אבצע", "אתקין", "אחזור", "מתבצע", "נבוא", "אעבור", "יגיע", "תגיע", "יבוא", "נקבענו",
         "לאבחן", "לבוא", "להגיע"}
DAYWORDS = {"מחר", "מחרתיים", "היום", "בשעה", "שעה", "בבוקר", "בערב", "בצהריים", 'אחה"צ', "הצהריים", "אחר"}
LABOUR = {"עבודה", "העבודה", "עבודת", "שעת", "שעות", "התקנה", "התקנת", "תיקון", "הרכבה", "פירוק", "טיפול", "ביקור"}
OTHER = {"אחר", "שונות", "אחרים"}
BARE = {"עבודה", "העבודה", "התקנה", "הרכבה", "פירוק", "חלק", "חלקים", "חומר", "חומרים", "ניאגרה", "ברז", "כיור", "אסלה", "צינור", "סיפון", "מקלחת", "אמבטיה"}  # a number right after one of these is its price, even with no ₪
UNITS = {"אינץ", "אינץ'", 'ס"מ', "סמ", "מטר", "מ'", "ליטר", "ל'", "יחידות", "יחידה", "מ\"מ", "מילימטר"}
FIXTURES = {"ניאגרה", "ברז", "כיור", "אסלה", "דוד", "צינור", "סיפון", "מקלחת", "אמבטיה", "שירותים", "ישרותים", "חלק", "חלקים", "חומר", "חומרים", "כלים"}
PROBLEM = {"נזילה", "נזילות", "סתימה", "סתום", "סתומה", "סתומים", "תקלה", "תקלות", "עובד", "עובדת", "עובדים", "פועל", "פועלת", "להחליף", "לתקן", "להתקין",
           "לפתוח", "לבדוק", "לאטום", "שבור", "שבורה", "נשבר", "נשברה", "מטפטף", "מטפטפת", "דולף", "דולפת", "טפטוף", "פיצוץ", "התפוצץ", "עובש", "רטיבות", "חסימה",
           "תקוע", "תקועה", "נתקע", "נסתם", "מציף", "מוצף", "הצפה", "ריח", "מדווח", "מדווחת", "להרכיב", "לנקות", "קלקול", "מקולקל", "מקולקלת"}
REPORT = {"מדווח", "מדווחת", "מבקש", "מבקשת", "מתקשר", "מתקשרת", "התקשר", "התקשרה", "אומר", "אומרת", "צריך", "צריכה", "רוצה", "דיווח", "דיווחה", "סיפר", "סיפרה",
          "רוצים", "צריכים", "מבקשים", "ביקש", "ביקשה", "ביקשו", "גר", "גרה", "גרים"}
STOP = {"מתחת", "מעל", "ליד", "אצל", "על", "את", "של", "עם", "בלי", "ללא", "בעוד", "עבור", "כי", "אם", "גם", "זה", "זאת", "יש", "אין", "לא", "כל", "או", "אבל", "מאז",
        "לפני", "אחרי", "עד", "מן", "לי", "לו", "לה", "אני", "הוא", "היא", "שעה", "שעת", "יום", "ביום", "תאריך", "מספר", "ב", "ל", "ו", "ש", "כ", "מ", "ה", "בבית", "בבקשה", "וגם", "ועוד", "עוד", "פלוס", "הערכה", "הצעה", "מחיר", "סכום", "עלות", "סהכ"}
UNIT = {"קומה", "דירה", "כניסה", "קומת", "דירת"}  # floor / apartment: part of the address, never the problem
STREET = {"רחוב", "רח", "דרך", "שדרות", "שד", "שדרת", "כיכר", "סמטת", "סמטה", "מבוא"}
PREFIX = {"בן", "בר", "אבן", "אבא", "הרב", "רבי", "שמואל", "יהודה", "שלמה", "חיים", "דוד", "משה", "יוסף", "אברהם", "שאול", "אליהו", "יצחק", "ד"}
NOT_NAME = STOP | VERBS | DAYWORDS | LABOUR | FIXTURES | PROBLEM | REPORT | STREET | OTHER | {"הלקוח", "הלקוחה", "טלפון", "נייד", "כתובת", "אבחון", "אבחן", "סלולרי", "פלאפון", "טל"}
WEEK = set(H.WEEKDAYS)
MONTHS = {"ינואר": 1, "פברואר": 2, "מרץ": 3, "מרס": 3, "אפריל": 4, "מאי": 5, "יוני": 6, "יולי": 7, "אוגוסט": 8, "ספטמבר": 9, "אוקטובר": 10, "נובמבר": 11, "דצמבר": 12}
LABELS = {"כתובת", "טלפון", "נייד", "סלולרי", "פלאפון", "טל", "גר", "גרה", "נדרשת", "נדרש", "פגישת", "פגישה", "אבחון"}  # words about the fields themselves, never part of the problem

_CITIES = ("ירושלים תל אביב חיפה ראשון לציון פתח תקווה אשדוד נתניה באר שבע בני ברק חולון רמת גן אשקלון רחובות בת ים בית שמש כפר סבא הרצליה חדרה מודיעין לוד רמלה רעננה "
           "רמת השרון הוד השרון גבעתיים קריית אונו קרית אונו נס ציונה ראש העין יבנה גדרה נהריה עכו טבריה צפת עפולה אילת כרמיאל נשר טירת כרמל קרית גת קריית גת "
           "קרית שמונה קריית שמונה קרית ים קריית ים קרית מוצקין קריית מוצקין קרית ביאליק קריית ביאליק קרית אתא קריית אתא אור יהודה יהוד גבעת שמואל כפר יונה זכרון יעקב "
           "קדימה צורן אלעד מודיעין עילית ביתר עילית נתיבות שדרות אופקים דימונה ערד קרית מלאכי קריית מלאכי קרית עקרון קריית עקרון רמת אביב סביון אזור שוהם")
CITY = {}  # first normalised word -> the longest phrases starting with it
for _p in re.split(r"(?<=[֐-׿]) (?=(?:ירושלים|תל|חיפה|ראשון|פתח|אשדוד|נתניה|באר|בני|חולון|רמת|אשקלון|רחובות|בת|בית|כפר|הרצליה|חדרה|מודיעין|לוד|רמלה|רעננה|הוד|גבעתיים|קריית|קרית|נס|ראש|יבנה|גדרה|נהריה|עכו|טבריה|צפת|עפולה|אילת|כרמיאל|נשר|טירת|אור|יהוד|גבעת|זכרון|קדימה|צורן|אלעד|ביתר|נתיבות|שדרות|אופקים|דימונה|ערד|סביון|אזור|שוהם)\b)", _CITIES):
    _w = _p.split()
    CITY.setdefault(_w[0], []).append(_w)
for _v in CITY.values():
    _v.sort(key=len, reverse=True)

PHONE = re.compile(r"(?<![0-9])0[0-9]{1,2}[- ]?[0-9]{3}[- ]?[0-9]{4}(?![0-9])")  # 0541234567, 054-123-4567, 054 123 4567
DATE = re.compile(r"^([0-9]{1,2})\.([0-9]{1,2})(?:\.([0-9]{2,4}))?$")
SLASH = re.compile(r"(?<![0-9.,:/])([0-9]{1,2})/([0-9]{1,2})(?:/([0-9]{2,4}))?(?![0-9:/])")
HEB = re.compile(r"[֐-׿]")


def nk(w: str) -> str:
    """A spelling-tolerant key ("הרצלייה" = "הרצליה")."""
    return w.replace("יי", "י").replace("וו", "ו")


def heb(t: str) -> bool:
    return bool(t) and bool(HEB.match(t[0]))


def verbish(t: str) -> bool:  # a verb or a relative clause ("להחליף", "שצריך"), never part of a name, label or street
    return len(t) >= 5 and t[0] in "לש" and t not in STREET


def has_problem(t: str) -> bool:
    return t in PROBLEM or (len(t) > 3 and t[0] in "והבלמש" and t[1:] in PROBLEM)


def city_at(toks: list[str], i: int) -> int:
    """Length (in tokens) of a city starting at toks[i] (a leading ב is allowed), else 0."""
    first = nk(toks[i])
    for cand in (first, first[1:] if first[0] in "במ" and len(first) > 3 else None):
        for phrase in CITY.get(cand, []) if cand else []:
            ok = len(toks) - i >= len(phrase) and all(nk(toks[i + k]) == phrase[k] or (k == 0 and cand != first and nk(toks[i])[1:] == phrase[0]) for k in range(len(phrase)))
            if ok:
                return len(phrase)
    return 0


_PRICED = re.compile(r"(?<![֐-׿])(?:[והב]?)(" + "|".join(sorted(map(re.escape, LABOUR | FIXTURES | OTHER), key=len, reverse=True)) + r")\s+([0-9]{1,6})(?![0-9])")


def split_priced(address: str | None) -> tuple[str | None, list[tuple[str, str]]]:
    """An address is never a thing with a price: "ברז 199", "עבודה 100 הגפן 5" -> the street part stays, each "<thing> <number>" is returned as (word, amount)
    for the caller to make an item. Used by BOTH paths (the model's output and the rules): a part word plus a number looks like a street plus a house number."""
    if not address:
        return address, []
    moved = [(m.group(1), m.group(2)) for m in _PRICED.finditer(address)]
    rest = _PRICED.sub(" ", address)
    rest = re.sub(r"\s*,\s*(?=,|$)|^\s*,\s*", "", re.sub(r"\s+", " ", rest)).strip(" ,")
    return rest or None, moved


def okname(t: str) -> bool:
    return heb(t) and len(t) >= 2 and t not in NOT_NAME and not has_problem(t) and not verbish(t) and not city_at([t], 0) and t not in WEEK and t[1:] not in WEEK


def okword(t: str) -> bool:  # a street / label word
    return heb(t) and t not in STOP and t not in VERBS and t not in DAYWORDS and not has_problem(t) and not verbish(t) and t not in REPORT


def money(v) -> str:
    return str(v.quantize(H.Decimal("0.01")))


def _clauses(toks, used):
    """[(start, end)] of the runs between separators."""
    out, s = [], 0
    for i, t in enumerate(toks + [","]):
        if t in SEP:
            if i > s:
                out.append((s, i))
            s = i + 1
    return out


VISIT_WORD = re.compile(r"פגישה|פגישת|ביקור|לבוא לראות|לראות")  # said alone it means a diagnosis visit; work only when a repair was agreed (work_marker)


def when_parts(text: str, now: datetime) -> tuple[str | None, str | None]:
    """Spoken/typed moment -> (local YYYY-MM-DD, local HH:MM); a part that was not understood is None. Rules only: no model, nothing stored."""
    toks = H.tokens(text)
    at, loc = H.find_time(toks), H.to_local(now)
    d = None
    dp = parse("אבוא " + text, now)["dpick"]  # "אבוא" is the cue the date parser needs
    if dp:
        try:
            d = date(dp[2] or loc.year, dp[1], dp[0])
            if dp[2] is None and d < loc.date():
                d = date(loc.year + 1, dp[1], dp[0])
        except ValueError:
            d = None
    elif (n := H.find_day(toks, loc)) is not None:
        d = loc.date() + timedelta(days=n)
    return (d.isoformat() if d else None), (f"{at[0]:02d}:{at[1]:02d}" if isinstance(at, tuple) else None)


def parse(text: str, now: datetime | None) -> dict:
    lines = [SLASH.sub(lambda m: ".".join(g for g in m.groups() if g), re.sub(r"(?<=[֐-׿])[-־](?=[֐-׿])", " ", ln)) for ln in text.splitlines()[:LINES] if ln.strip()]
    T = [H.tokens(ln)[:TOKS] for ln in lines]
    used = [set() for _ in T]
    mark = lambda li, a, b: used[li].update(range(a, b))
    flat_vat = [t for ts in T for t in ts]

    # ---- phone: written, or a run of digits (spoken or not) that starts with "אפס" / 0, consumed even when partial ----
    phone = None
    m = PHONE.search(text)
    phone = (m.group(0) if " " not in m.group(0) and m.group(0).count("-") < 2 else H.phone_from_speech(re.sub(r"[ -]", " ", m.group(0)).split())) if m else None
    phone = phone or H.phone_from_speech(flat_vat)
    for li, ts in enumerate(T):
        i = 0
        while i < len(ts):
            if ts[i] == "אפס" or (ts[i].isascii() and ts[i].isdigit() and ts[i][0] == "0" and len(ts[i]) >= 2):
                j = i
                while j < len(ts) and (ts[j] in H.DIGIT_WORDS or (ts[j].isascii() and ts[j].isdigit()) or (ts[j] == "-" and j + 1 < len(ts) and (ts[j + 1] in H.DIGIT_WORDS or ts[j + 1].isdigit()))):
                    j += 1
                if j - i >= 3 or (j - i >= 1 and ts[i][0] == "0" and len(ts[i]) >= 9) or (ts[i][0] == "0" and sum(len(x) for x in ts[i:j] if x.isdigit()) >= 9):
                    mark(li, i, j)
                i = max(j, i + 1)
            else:
                i += 1

    # ---- date, and the VAT phrase ----
    dates = []  # (li, i, date-tuple)
    for li, ts in enumerate(T):
        for i, t in enumerate(ts):
            m = DATE.match(t)
            if m and i not in used[li] and not (i + 1 < len(ts) and (ts[i + 1] in H.CURRENCY or ts[i + 1] in ("שעות", "דקות"))) and (i == 0 or ts[i - 1] not in ("מאז", "לפני", "עד", "₪")):
                d, mo, y = int(m[1]), int(m[2]), m[3]
                if 1 <= d <= 31 and 1 <= mo <= 12 and (y is not None or m[3] is None):
                    dates.append((li, i, (d, mo, None if y is None else int(y) + (2000 if len(y) <= 2 else 0))))
    for li, ts in enumerate(T):  # "8 בדצמבר", "8 דצמבר 2026"
        for i, t in enumerate(ts[:-1]):
            m = ts[i + 1]
            mo = MONTHS.get(m[1:] if m[0] == "ב" else m) or MONTHS.get(m)
            if t.isascii() and t.isdigit() and 1 <= int(t) <= 31 and i not in used[li] and mo:
                y = int(ts[i + 2]) if i + 2 < len(ts) and re.fullmatch(r"20[0-9]{2}", ts[i + 2]) else None
                dates.append((li, i, (int(t), mo, y)))
                used[li].update(range(i + 1, i + 3 if y else i + 2))
    for li, ts in enumerate(T):
        for i, t in enumerate(ts):
            if t == 'מע"מ':
                a = i - 1 if i and ts[i - 1] in VAT_JOIN else i
                if a >= 1 and ts[a - 1] == "ו" and ts[a] == "עוד":
                    a -= 1
                mark(li, a, i + 1)

    # ---- time of day / day / verbs ----
    masked = []  # the tokens the time parser may look at: money and phone digits are hidden so "ב-50" is never an hour
    for li, ts in enumerate(T):
        mk = list(ts)
        for i in used[li]:
            mk[i] = "#"
        for dl, di, _ in dates:
            if dl == li:
                mk[di] = "#"
        masked += mk + [","]
    amts = []  # (li, a, b, value, cur_idx)
    for li, ts in enumerate(T):
        mk = [("#" if (li, i) in {(a, b) for a, b, _ in dates} else t) for i, t in enumerate(ts)]
        for a in H.amounts(mk):
            v = a["value"]
            nxt = ts[a["end"]:a["end"] + 2]
            vat_next = bool(nxt) and (nxt[0] == 'מע"מ' or (nxt[0] in VAT_JOIN and nxt[1:2] == ['מע"מ']) or (nxt[0] == "ו" and nxt[1:2] == ["עוד"]))
            bare = a["start"] > 0 and a["end"] == a["start"] + 1 and ts[a["start"] - 1] in BARE and ts[a["start"]].isascii() and ts[a["start"]].isdigit() and not ts[a["start"]].startswith("0") and len(ts[a["start"]]) <= 6 and not (nxt and nxt[0] in UNITS)
            if v is not None and (a["currency"] or vat_next or bare) and not (a["start"] in used[li] and not vat_next and not a["currency"]):
                if mk[a["start"]][0].isdigit() and mk[a["start"]].startswith("0") and len(mk[a["start"]]) > 1:
                    continue  # a phone part
                amts.append((li, a["start"], a["end"], v))
    verbs = any(t in VERBS for t in flat_vat)
    at = H.find_time([t for t in masked])
    cue = verbs or at is not None
    dpick = dates[0] if dates and (verbs or at is not None) else None
    when, wask = None, None
    if now is not None and (dpick or cue):
        if dpick:
            if at is None:
                wask = H.HOUR_QUESTION
            elif isinstance(at, str):
                wask = at
            else:
                d, mo, y = dpick[2]
                today = H.to_local(now).date()
                try:
                    day = date(y or today.year, mo, d)
                    if y is None and day < today:
                        day = date(today.year + 1, mo, d)
                    utc = H.from_local(datetime.combine(day, time(*at)))
                    when, wask = (utc, None) if utc and utc > now else (None, "המועד כבר עבר או אינו קיים. מתי?")
                except ValueError:
                    wask = "התאריך אינו תקין. מתי?"
        else:
            when, wask = H.parse_when(" ".join(masked), now)
    time_found = when is not None or wask is not None
    if time_found:  # the words of the time are not part of the problem or the address
        if dpick:
            used[dpick[0]].add(dpick[1])
        for li, ts in enumerate(T):
            for i, t in enumerate(ts):
                if t in VERBS or t in DAYWORDS or t == "מחרתיים" or re.fullmatch(r"[0-9]{1,2}:[0-9]{2}", t) or (t.startswith("ב") and t[1:] in H.W) or t in ("וחצי", "ורבע"):
                    used[li].add(i)
                if t in ("יום", "ביום") and i + 1 < len(ts) and ts[i + 1] in WEEK:
                    used[li].update((i, i + 1))
    else:
        for li, ts in enumerate(T):
            for i, t in enumerate(ts):
                if t in VERBS:
                    used[li].add(i)

    # ---- items ----
    diag_at = None
    for li, ts in enumerate(T):
        for i, t in enumerate(ts):
            if ("אבחן" in t or "אבחון" in t) and diag_at is None:
                if not any(x in ("בלי", "ללא") for x in ts[max(0, i - 2):i]):
                    diag_at = (li, i)
    items, loose = [], []
    for li, a, b, v in amts:
        ts = T[li]
        end = b + 1 if b < len(ts) and ts[b] in H.CURRENCY else b
        start = a - 1 if a and ts[a - 1] == "₪" else a
        j = start - 1
        while j >= 0 and ts[j] in (":", "-", "–", "ב", "של", "עלות", "בסך") and j not in used[li]:
            j -= 1
        words = []
        thing = end == b and start == a and a > 0 and ts[a - 1] in BARE and not (b < len(ts) and ts[b] in H.CURRENCY)  # a bare "ברז 199": the one word before the number is the thing
        while j >= 0 and len(words) < (1 if thing else 2) and j not in used[li] and okword(ts[j]) and ts[j] not in SEP:
            words.insert(0, ts[j])
            j -= 1
        if not words and end < len(ts):  # "50 ש"ח לניאגרה" / "מאה על העבודה"
            k = end + (1 if ts[end] in ("עבור", "על") else 0)
            if k < len(ts) and k not in used[li] and heb(ts[k]) and not (ts[k] in ("על", "עבור")):
                w = ts[k][1:] if ts[k][0] == "ל" and len(ts[k]) > 3 and k == end else ts[k]
                if k != end or ts[k][0] == "ל":
                    if okword(w) or w in LABOUR:
                        words = [w[1:] if w[0] == "ה" and w[1:] in LABOUR else w]
                        mark(li, k, k + 1)
        if words and len(words[0]) > 3 and words[0][0] == "ו" and (words[0][1:] in LABOUR or words[0][1:] in FIXTURES or j < 0 or ts[j] in SEP):
            words[0] = words[0][1:]
        mark(li, start, end)
        if not words:
            loose.append((li, a, v))
        else:
            kind = "labor" if any(w in LABOUR for w in words) else "other" if words[0] in OTHER else "part"
            if kind != "part":
                mark(li, j + 1, start)  # a part's name stays in the problem ("להחליף ניאגרה"); "עבודה" does not
            items.append(((li, a), {"kind": kind, "description": " ".join(words)[:200], "amount": money(v), "source": "ai_extracted"}))
    fee = None
    if diag_at:  # an amount with no noun, said after "אבחון", is the visit's fee (as before)
        fee = next((x for x in loose if (x[0], x[1]) > diag_at), None)
        loose = [x for x in loose if x is not fee]
    for n, (li, a, v) in enumerate(loose):
        has_labor = any(it["kind"] == "labor" for _, it in items)
        items.append(((li, a), {"kind": "other" if has_labor or n else "labor", "description": "סכום" if has_labor or n else "עבודה", "amount": money(v), "source": "ai_extracted"}))
    items = [it for _, it in sorted(items, key=lambda x: x[0])][:50]
    vf = H.vat(flat_vat)
    add, vsrc, included = vf != "none", "ai_inference" if vf is None else "original", vf == "included"

    # ---- name: "X מדווחת ...", "לקוח: X", then address, then the lead clause, then "אצל X" ----
    name = None
    for li, ts in enumerate(T):
        if name:
            break
        for i, t in enumerate(ts):
            if t in ("לקוח", "לקוחה", "הלקוח", "הלקוחה") and i + 1 < len(ts) and i + 1 not in used[li]:
                k = i + 1 + (ts[i + 1] == ":")
                w = []
                while k < len(ts) and len(w) < 3 and k not in used[li] and okname(ts[k]):
                    w.append(ts[k]); k += 1
                if w:
                    name = " ".join(w); mark(li, i - (i > 0 and ts[i - 1] == "שם"), k)
                    break
            if t in REPORT and t not in ("צריך", "צריכה", "צריכים") and 1 <= i <= 3 and all(okname(x) and x not in used[li] for x in ts[:i]) and li == 0:
                name = " ".join(ts[:i]); mark(li, 0, i)
                break

    # ---- address ----
    spans = []  # (li, s, e, text)
    for li, ts in enumerate(T):
        cl = _clauses(ts, used[li])
        i = 0
        while i < len(ts):
            if i in used[li] or not heb(ts[i]):
                i += 1
                continue
            cs, ce = next(((s, e) for s, e in cl if s <= i < e), (i, i + 1))
            free = sum(1 for k in range(cs, ce) if k not in used[li])
            end = None
            c = city_at(ts, i)
            kw = ts[i][1:] if ts[i].startswith("ב") and ts[i][1:] in STREET else ts[i]
            j = i + c

            def street(k):  # a keyword at k: up to 3 name words and a house number
                e = k + 1 + (k + 1 < len(ts) and ts[k + 1] == "'")
                w = 0
                while e < len(ts) and w < 3 and e not in used[li] and okword(ts[e]) and not city_at(ts, e) and ts[e] not in STREET and ts[e] not in UNIT:
                    e += 1; w += 1
                if w == 0:
                    return None
                return e + 1 if e < len(ts) and ts[e].isdigit() and len(ts[e]) <= 3 and e not in used[li] else e

            def wordnum(k):  # "הרצל 10", "בן גוריון 5"; in a sentence one word (two after a prefix word like בן), in a clause of its own up to three
                w = []
                while k + len(w) < len(ts) and len(w) < 3 and k + len(w) not in used[li] and okword(ts[k + len(w)]) and ts[k + len(w)] not in FIXTURES and ts[k + len(w)] not in UNIT and not city_at(ts, k + len(w)):
                    w.append(ts[k + len(w)])
                e = k + len(w)
                if not w or e >= len(ts) or not ts[e].isdigit() or len(ts[e]) > 3 or e in used[li]:
                    return None
                if free == len(w) + 1 and ce - cs >= len(w) + 1:
                    return e + 1
                return e + 1 if len(w) == 1 or (len(w) == 2 and w[0] in PREFIX) else None

            if c:
                end = j
                if j < len(ts) and ts[j] in STREET and j not in used[li]:
                    end = street(j) or j
                elif j < len(ts) and j not in used[li]:
                    end = wordnum(j) or j
            elif kw in STREET:
                end = street(i)
            else:
                end = wordnum(i)
            while end and end + 1 < len(ts) and ts[end] in UNIT and end not in used[li] and end + 1 not in used[li]:
                end += 2  # "קומה שלישית", "דירה 4"
            if end and end > i:
                spans.append((li, i, end))
                mark(li, i, end)
                i = end
            else:
                i += 1
    addr = []
    for li, s, e in spans:
        ts = T[li]
        words = ts[s:e]
        if words and words[0][0] in "במ" and len(words[0]) > 3 and (city_at([words[0][1:]], 0) or words[0][1:] in STREET):
            words[0] = words[0][1:]
        addr.append((li, s, " ".join(words).replace(" '", "'")))
    joined = []
    for (li, s_, w), e_ in zip(addr, [e for _, _, e in spans]):
        if joined and joined[-1][0] == li and joined[-1][1] == s_:
            joined[-1][2] += " " + w
        else:
            joined.append([li, s_, w])
        joined[-1][1] = e_
    address = ", ".join(w for _, _, w in joined[:3]) or None
    address, moved = split_priced(address)  # the last guard: whatever the finder took, an address is never a priced thing
    for word, amount in moved:
        if not any(it["amount"] == money(H.Decimal(amount)) for it in items):
            items.append({"kind": "labor" if word in LABOUR else "other" if word in OTHER else "part", "description": word, "amount": money(H.Decimal(amount)), "source": "ai_extracted"})

    # ---- lead name ----
    if name is None and T:
        for li, ts in enumerate(T[:1]):
            cl = _clauses(ts, used[li])
            if cl:
                s, e = cl[0]
                w = [ts[k] for k in range(s, e) if k not in used[li]]
                if 1 <= len(w) <= 3 and all(okname(x) for x in w) and not any(heb(ts[k]) is False for k in range(s, e) if k not in used[li]):
                    name = " ".join(w); mark(li, s, e)
    if name is None and T:  # no separators: "משה לוי 050-1234567 סתימה...": the words before the first thing that is not a name
        ts, k = T[0], 0
        while k < len(ts) and k < 3 and k not in used[0] and okname(ts[k]):
            k += 1
        if k >= 2 or (k == 1 and (k >= len(ts) or k in used[0])):
            name = " ".join(ts[:k]); mark(0, 0, k)
    if name is None:
        for li, ts in enumerate(T):
            for i, t in enumerate(ts):
                if t == "אצל" and name is None:
                    k, w = i + 1, []
                    while k < len(ts) and len(w) < 2 and k not in used[li] and okname(ts[k]) and not (ts[k][0] in "במ" and city_at(ts, k)):
                        w.append(ts[k]); k += 1
                    if w:
                        name = " ".join(w); mark(li, i, k)

    # ---- problem ----
    title = None
    cands = []
    for li, ts in enumerate(T):
        for s, e in _clauses(ts, used[li]):
            corr = {k for k, t in enumerate(ts) if t in ("רגע", "סליחה") or t == "לא" and ts[k + 1:k + 2] == ["רגע"]}  # a self-correction marker is not part of the problem
            w = [t for k, t in enumerate(ts[s:e], s) if k not in used[li] and k not in corr and (heb(t) or t.isdigit()) and t not in LABELS]
            while w and (w[0] in REPORT or w[0] in ("על", "ש", "את")):
                w.pop(0)
            if w and any(heb(t) for t in w):
                cands.append(w)
    pick = next((w for w in cands if any(has_problem(t) for t in w)), None) or next((w for w in cands if any(len(t) >= 3 and heb(t) and t not in NOT_NAME - FIXTURES for t in w)), None)
    if pick:
        title = " ".join(pick)[:200]
    return {"name": name, "phone": phone, "address": address, "title": title, "items": items, "add_vat": add, "vat_source": vsrc, "vat_included": included,
            "when": when, "when_ask": wask, "dpick": dpick[2] if dpick else None, "time_found": time_found, "diag_at": diag_at, "fee": fee, "money": bool(items or fee), "tokens": flat_vat,
            "work_marker": bool(re.search(r"ביקור עבודה|קבענו (?:את )?(?:ה)?(?:תיקון|עבודה)|מועד העבודה|מועד עבודה|פגישת עבודה|לעבודה|העבודה תתבצע|לבצע את העבודה", text)) or any(
                t in ("עבודה", "העבודה") and not any(a[0] == li and a[1] == i + 1 for a in amts) for li, ts in enumerate(T) for i, t in enumerate(ts))}
