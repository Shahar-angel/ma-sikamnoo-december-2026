"""What the model may put in a proposal. The model interprets what was said; this file checks, leniently, that the professional's own words
(in any turn) support it. The live transcript spells numbers as Hebrew words, typing uses digits: both count. A number, a date, an hour or a
phone that nobody said comes back as None, and the server asks for it. Pure functions."""
import difflib
import re
from datetime import date, datetime, time
from decimal import Decimal, InvalidOperation

from app.agents import hebrew as H
from app.agents.extract import phone as il_phone


# a self-correction inside one utterance: what follows replaces what came before
CORRECTION = re.compile(r"(?<![א-ת])(?:או ליתר דיוק|ליתר דיוק|לא|סליחה|בעצם|רגע|תיקון)(?![א-ת])")
REFUSED = re.compile(r"(?<![א-ת])לא[ \t]+ב(?=[א-ת0-9-])")  # "לא בעשר": no comma, so it refuses the hour rather than corrects it
DATE_QUESTION = "לאיזה תאריך?"
PAST = "המועד כבר עבר"
DAY_NAMES = ("שני", "שלישי", "רביעי", "חמישי", "שישי", "שבת", "ראשון")  # by date.weekday()
STREET_WORDS = {"רחוב", "רח", "שדרות", "שד", "דרך", "בית", "דירה", "קומה", "כניסה", "מספר", "שכונת"}


def day_he(d: date) -> str:
    """"יום ראשון 10.01.2027": a date is always shown with its weekday, so nobody is asked for one."""
    return f"יום {DAY_NAMES[d.weekday()]} {d:%d.%m.%Y}"


def variants(t: str) -> set:
    """H.term_variants, plus two joined prefixes on a name ("ולמשה")."""
    return set(H.term_variants(t)) | (set(H.term_variants(t[2:])) if t[:2] in ("ול", "וב", "ומ", "וש", "וה") and len(t) > 3 else set())


def _tokens(text: str) -> list[str]:
    return [w[1:] if w in ("למחר", "למחרתיים", "להיום") else w for w in H.tokens(text)]


def _weekdays(toks: list[str], skip: set) -> tuple[set[int], set[int]]:
    """The weekdays named (as date.weekday()) and the token indexes that name them."""
    days, used = set(), set()
    for i, t in enumerate(toks):
        if i in skip:
            continue
        prev = toks[i - 1] if i else ""
        if prev in ("יום", "ביום", "ליום") and (t in H.WEEKDAYS or t in H.LETTER_DAY):
            days.add(H.WEEKDAYS[t] if t in H.WEEKDAYS else H.LETTER_DAY[t])
        elif t[:1] in ("ב", "ל") and t[1:] in H.BARE_DAY:
            days.add(H.BARE_DAY[t[1:]])
        elif t == "שני" and (n := toks[i + 1:i + 2]) and n[0].startswith("ה") and H._ordinal(n[0]):  # "שני העשירי"
            days.add(0)
        elif t in H.BARE_DAY and toks[i + 1:i + 2] != ["לציון"]:  # "ראשון בעשר", not the town
            days.add(H.BARE_DAY[t])
        else:
            continue
        used.add(i)
    return days, used


def _without_refused_dates(text: str) -> str:
    """"לא בשלישי לינואר, בעשירי לינואר": a day said with "לא" right before it is not the day."""
    found = list(H.TOK.finditer(text))
    toks = [m[0].replace("״", '"') for m in found]
    spans = [u for *_, u, _ in H.explicit_dates(toks)] + [{i} for i in _weekdays(toks, set())[1]]
    done = len(toks)
    for used in sorted(spans, key=lambda u: (min(u), len(u)), reverse=True):  # from the end, and the longest reading of a place first
        start = min(used) - (toks[min(used) - 1] in ("יום", "ביום", "ליום") if min(used) else 0)
        if start and max(used) < done and toks[start - 1] == "לא":
            text = text[:found[start - 1].start()] + text[found[max(used)].end():]
            done = start - 1
    return text


def _date_evidence(toks: list[str], local_now: datetime) -> dict | None:
    """What the words say about a date, or None when they say nothing about one."""
    mentions = H.explicit_dates(toks)
    explicit = [(d, m, y) for d, m, y, _, _ in mentions]
    used = set().union(*(u for *_, u, _ in mentions)) if mentions else set()
    exact = set()
    for i, t in enumerate(toks):
        if t in ("היום", "מחר", "מחרתיים", "עוד", "בעוד"):
            d, took = H.find_date(toks[i:i + 4], local_now)
            if d and (t not in ("עוד", "בעוד") or 0 in took):
                exact.add(d)
    weekdays, _ = _weekdays(toks, used)
    vague = bool({"הבא", "הבאה", "הקרוב", "הקרובה"} & set(toks)) or any(a in ("בעוד", "עוד", "סוף", "בסוף") and b in ("חודש", "חודשיים", "השבוע", "החודש")
                                                                        for a, b in zip(toks, toks[1:]))
    return {"explicit": explicit, "exact": exact, "weekdays": weekdays, "vague": vague} if explicit or exact or weekdays or vague else None


def _consistent(d: date, ev: dict, today: date) -> bool:
    """Do these words support this date? A day number beats a weekday; היום / מחר / מחרתיים alone mean exactly that."""
    ahead = (d - today).days
    if ev["explicit"]:
        return any(d.day == n and (d.month == m if m else 0 <= ahead <= 62) and (y is None or d.year == y) for n, m, y in ev["explicit"])
    if ev["weekdays"]:
        return d.weekday() in ev["weekdays"] and 0 <= ahead <= 21
    if ev["exact"]:
        return d in ev["exact"]
    return 0 <= ahead <= 62


def _number_runs(toks: list[str]) -> list[tuple[int, int, int]]:
    """Every run of number words that is one number -> (start, end, value). "אפס" is 0; "שלוש ארבע" is two runs."""
    out, i = [], 0
    while i < len(toks):
        if toks[i] in ("אפס", "ואפס"):
            out.append((i, i + 1, 0))
        elif H.norm(toks[i]) in H.W and H.number([H.norm(toks[i])]) is not None:
            j = i + 1
            while j < len(toks) and H.norm(toks[j]) in H.W and H.number([H.norm(x) for x in toks[i:j + 1]]) is not None:
                j += 1
            out.append((i, j, H.number([H.norm(x) for x in toks[i:j]])))
            i = j - 1
        i += 1
    return out


def _digit_runs(toks: list[str]) -> list[str]:
    """Every number in the order said, as digits: "אפס חמש ארבע", "054", "שלושים ושלוש" -> pieces of a phone."""
    words = {a: str(v) for a, _, v in _number_runs(toks)}
    return [words.get(i, t) for i, t in enumerate(toks) if i in words or t.isascii() and t.isdigit()]


def _in_digits(text: str) -> str:
    """The text with number words written as digits ("אבי חמש" -> "אבי 5"), for an e-mail dictated aloud."""
    found = list(H.TOK.finditer(text))
    for a, b, v in reversed(_number_runs([m[0] for m in found])):
        text = text[:found[a].start()] + str(v) + text[found[b - 1].end():]
    return text


def _hour_supported(mt: time, toks: list[str], used: set, local_now: datetime) -> bool:
    """Was this hour said: as digits, as a number word, "וחצי", "רבע ל", "בצהריים"? `used`: the tokens that are a date or a weekday."""
    am, pm = H.day_half(toks)
    if pm and mt.hour < 12 or am and mt.hour >= 12:
        return False
    rest = [t for i, t in enumerate(toks) if i not in used]
    if f"{mt.hour}:{mt.minute:02}" in rest or f"{mt.hour:02}:{mt.minute:02}" in rest:
        return True
    if {"בעוד", "עוד"} & set(rest) and {"שעה", "שעתיים", "דקות"} & set(rest):
        return 0 <= (datetime.combine(local_now.date(), mt) - local_now).total_seconds() <= 12 * 3600
    plain = [t[1:] if t[:1] in "בל" and t[1:] in H.W else t for t in rest]
    nums = {v for _, _, v in _number_runs(plain)} | {int(t) for t in plain if t.isdigit()}
    noon = {"בצהריים", "בצהרים"} & set(rest) and mt.hour in (12, 13)
    if not ({mt.hour, mt.hour % 12 or 12} & nums) and not noon:
        return False
    if mt.minute == 0:
        return not ("וחצי" in rest or "ורבע" in rest)
    if mt.minute == 30:
        return "וחצי" in rest or "חצי" in rest or 30 in nums
    return mt.minute in nums or mt.minute in (15, 45) and bool({"ורבע", "רבע", "ברבע"} & set(rest))


def _durations(toks: list[str]) -> tuple[set[int], set[int]]:
    """Lengths of time as said -> (minutes, whole hours): "חצי שעה", "שעה וחצי", "שעתיים", "שלוש שעות"."""
    minutes, hours = set(), set()
    for i, t in enumerate(toks):
        half = 30 if toks[i + 1:i + 2] == ["וחצי"] else 15 if toks[i + 1:i + 2] == ["ורבע"] else 0
        prev = toks[i - 1] if i else ""
        after = toks[i + 1] if i + 1 < len(toks) else ""
        if t in ("ביום", "יום") and after not in H.WEEKDAYS and after not in H.LETTER_DAY:  # "תדחה ביום"
            minutes.add(1440)
        elif t == "ביומיים":
            minutes.add(2880)
        elif t == "בשבוע" and after != "הבא":
            minutes.add(10080)
        if t.endswith("שעתיים") and len(t) <= 7:
            minutes.add(120 + half)
            hours.add(2)
        elif t in ("שעה", "בשעה", "לשעה", "ושעה"):
            if prev.endswith("חצי"):
                minutes.add(30)
            elif prev.endswith("רבע"):
                minutes.add(15)
            elif not (prev.isdigit() or H.norm(prev) in H.W):
                minutes.add(60 + half)
                hours.add(1)
        elif t in ("דקות", "דקה") and i:
            j = max(0, i - 3)
            n = int(prev) if prev.isdigit() else next((x for x in (H.number([H.bn(w) for w in toks[k:i]]) for k in range(j, i)) if x), None)
            if n:
                minutes.add(n)
        elif t.endswith("רבעי") and toks[i + 1:i + 2] == ["שעה"]:
            minutes.add(45)
        elif t == "שעות" and i:
            n = int(prev) if prev.isdigit() else H.number([H.bn(prev)])
            if n is not None:
                minutes.add(n * 60 + half)
    return minutes, hours


def _from_hour(toks: list[str]) -> set[int]:
    """"בעשר לאחת עשרה" when moving: the first hour is where it is now, only the second is the new time."""
    if not re.search("תזיז|להזיז|תדחה|לדחות|תקדים|להקדים|תעביר|להעביר", " ".join(toks)):
        return set()
    for i, t in enumerate(toks[:-1]):
        if t[:1] == "ב" and t[1:] in H.W:
            j = i + 1
            if toks[j:j + 1] in (["עשרה"], ["עשר"]):
                j += 1
            if j < len(toks) and toks[j][:1] == "ל" and toks[j][1:] in H.W:
                return set(range(i, j))
    return set()


class Said:
    def __init__(self, turns: list[str], now: datetime):
        self.now = now
        self.turns = turns
        self.day = self.at = None  # what is known of an open item's date and hour: kept until both are there
        self.unwritten = None  # something said that cannot be written (a mixed-language e-mail): told once
        self.tried = {}  # values refused on an earlier turn: a text, name, address or date the model repeats is accepted
        self.refused = {}  # values refused now
        self.asked_far = None  # a far date the item already holds
        self.sure = False  # they were asked about a night hour and answered
        self.own = set()  # the professional's own saved details: "אני" as the accessibility contact
        self.tokens = [_tokens(t) for t in turns]
        # each turn, cut where it was corrected
        self.parts = [[_tokens(p) for p in CORRECTION.split(_without_refused_dates(t))] for t in turns]
        self.words = {v for toks in self.tokens for t in toks for v in variants(t)}
        self.phones = []
        for t, toks in zip(turns, self.tokens):  # digits as typed by the transcription, then digit words: "מהשיטה 11, 052-..." must not merge
            written = [p for m in re.findall(r"(?<![0-9])0[0-9]{1,2}[- ]?[0-9]{3}[- ]?[0-9]{4}(?![0-9])", t) if (p := il_phone(m))]
            self.phones += written or [p for p in [H.phone_from_speech(toks)] if p]
        self.digits = [d for toks in self.tokens for d in _digit_runs(toks)]
        found = [(toks, a) for toks in self.tokens for a in H.amounts(toks) if a["value"] is not None]
        self.amounts = {a["value"] for _, a in found}
        for toks, a in found:  # "אלף וחצי" is 1500, "מאה וחצי" 150
            if toks[a["end"]:a["end"] + 1] == ["וחצי"] and a["value"] % 100 == 0:
                self.amounts.add(a["value"] + (500 if a["value"] % 1000 == 0 else 50))
        for toks in self.tokens:  # "1.5 אלף"
            run = H.amounts(toks)
            self.amounts |= {a["value"] * 1000 for a, b in zip(run, run[1:]) if a["value"] is not None and a["end"] == b["start"] and toks[b["start"]] == "אלף"}
        self.numbers = self.amounts | {Decimal(m) for t in turns for m in re.findall(r"[0-9]+", t)}
        # a value said, then a correction that starts with another one: the first is replaced
        self.fixed_amounts, self.fixed_phones = {}, {}
        for turn in turns:
            cut = CORRECTION.split(turn)
            for before, after in zip(cut, cut[1:]):
                was, now_ = H.amounts(_tokens(before)), H.amounts(_tokens(after.lstrip(" ,.-ל")))
                if was and now_ and now_[0]["start"] == 0:
                    self.fixed_amounts[was[-1]["value"]] = now_[0]["value"]
                old, new = H.phone_from_speech(_tokens(before)), H.phone_from_speech(_tokens(after))
                if old and new:
                    self.fixed_phones[old] = new

    def _word(self, t: str) -> bool:
        """This word was said, or one spelled almost like it."""
        return t in self.words or len(t) > 2 and bool(difflib.get_close_matches(t, self.words, 1, 0.75))

    def name(self, v: str) -> str | None:
        """Every word of a name was said, allowing a close spelling and a one-letter prefix ("לדנה")."""
        toks = H.tokens(v)
        return v if toks and all(self._word(t) for t in toks) else None

    def address(self, v: str) -> tuple[str | None, bool]:
        """(the address to keep, was a number left out). A street or town word must have been said; numbers are compared as numbers, in words
        or digits. A number nobody said is cut out and asked for, and the rest stays."""
        found = list(H.TOK.finditer(v))
        toks = [m[0].replace("״", '"') for m in found]
        spans = H.amounts(toks)
        number_at = {i for a in spans for i in range(a["start"], a["end"])}
        words = [t for i, t in enumerate(toks) if i not in number_at and t[0].isalpha() and len(t) > 1 and t not in STREET_WORDS]
        if not any(variants(t) & self.words or self._word(t) for t in words):
            return None, False
        bad = [a for a in spans if a["value"] not in self.numbers and not set(toks[a["start"]:a["end"]]) <= self.words]
        for a in reversed(bad):
            v = v[:found[a["start"]].start()] + v[found[a["end"] - 1].end():]
        return " ".join(v.split()).strip(" ,-"), bool(bad)

    def phone(self, v: str) -> str | None:
        digits = re.sub(r"\D", "", v or "")
        for p in reversed(self.phones):
            if re.sub(r"\D", "", p) == digits:
                return self.fixed_phones.get(p, p)
        if whole := il_phone(v):  # dictated in pieces over several turns, or in number words: the pieces in order, never a digit more
            want = re.sub(r"\D", "", whole)
            for i in range(len(self.digits)):
                got = ""
                for run in self.digits[i:]:
                    got += run
                    if got == want:
                        return whole
                    if not want.startswith(got):
                        break
        return self.phones[-1] if self.phones else None  # the digits come from what was said, never from the model

    def email(self, v: str) -> str | None:
        from app.api.ai import spoken_email
        low = v.lower()
        heard = [x.lower() for t in self.turns for x in (t, _in_digits(t))]
        said_at = [spoken_email(x).lower() for x in heard]
        if any(low in x for x in said_at + heard):
            return v
        # "אבי שטרודל ג'ימייל נקודה קום": the name was said in Hebrew and cannot be compared letter by letter; the "@", the provider and any
        # digits must have been said, and the card shows the address before it is saved
        local, _, domain = low.partition("@")
        provider = domain.split(".")[0]
        said_at = [x for x in said_at if "@" in x]
        ok = provider and any(provider in x for x in said_at) and all(Decimal(d) in self.numbers or any(d in x for x in said_at) for d in re.findall(r"[0-9]+", local))
        return v if ok else None

    def amount(self, v) -> str | None:
        try:
            d = Decimal(str(v))
        except InvalidOperation:
            return None
        d = self.fixed_amounts.get(d) or d
        return f"{d:.2f}" if d > 0 and d in self.amounts else None

    def number(self, v, hours: bool = False) -> int | None:
        """An int field: a number said, or a length of time said ("חצי שעה" = 30 minutes, "שעתיים לפני" = 2 hours)."""
        if not isinstance(v, int):
            return None
        said = [_durations(toks) for toks in self.tokens]
        if v < 0 and not any(w in x for x in self.turns for w in ("קדים", "קדם", "לפני")):  # earlier only when said so
            return None
        if any(abs(v) in s[1 if hours else 0] for s in said) or Decimal(abs(v)) in self.numbers:
            return v
        return 0 if v == 0 and hours and {"בלי", "אפס", "תבטל", "לבטל", "בטל"} & {t for toks in self.tokens for t in toks} else None

    # ---- date and hour ----
    def _day(self, md: date | None, kept: date | None, repeated: bool) -> date | None:
        local_now = H.to_local(self.now)
        today = local_now.date()
        md = md if md and md >= today else None
        for n in range(len(self.parts) - 1, -1, -1):  # the latest words that speak of a date decide
            for toks in reversed(self.parts[n]):
                ev = _date_evidence(toks, local_now)
                if not ev:
                    continue
                if n < len(self.parts) - 1 and kept:  # older words never replace what the item already holds
                    return md if md and _consistent(md, ev, today) else kept
                if md and _consistent(md, ev, today):
                    return md
                d = H.find_date(toks, local_now)[0]
                if d and _consistent(d, ev, today):
                    return d
                return md if md and repeated and not ev["explicit"] else None
        if md and (md == kept or repeated):
            return md
        # "לאיזה תאריך?" -> "עשרה": a bare number answers it
        bare = [t for t in (self.tokens[-1] if self.tokens else []) if t[0].isalnum()]
        if md and not kept and len(bare) == 1 and (bare[0].removeprefix("ה") == str(md.day) or H.number([bare[0].removeprefix("ה")]) == md.day):
            return md
        return kept

    def _hours(self, local_now: datetime) -> list[tuple]:
        """(turn, tokens, the rules' reading, said am/pm, tokens that are a date, refused), latest first. "בשמונה בערב, בעצם בתשע" stays in the evening."""
        out, later = [], []  # "בערב" said on its own, after the hour was asked about, belongs to that hour
        alone = [[w for toks in turn for w in toks if w in ("בבוקר", "בערב", "בלילה", 'אחה"צ')]
                 if not any(isinstance(H.find_time(toks), tuple) for toks in turn) else [] for turn in self.parts]
        for n, (text, turn) in enumerate(zip(self.turns, self.parts)):
            later = [w for words in alone[n + 1:] for w in words]
            half, rows = later[-1:], []
            for toks in turn:
                used = H.find_date(toks, local_now)[1].union(*(u for *_, u, _ in H.explicit_dates(toks)))
                used |= _weekdays(toks, used)[1] | _from_hour(toks)
                own = [w for w in ("בבוקר", "בערב", "בלילה", 'אחה"צ') if w in toks] or (["אחרי", "הצהריים"] if H.day_half(toks)[1] else [])
                t = H.find_time(toks if own else toks + half, used)
                half = own or half
                rows.append((n, toks + ([] if own else half), t, bool(half), used))
            refused = sum(isinstance(r[2], tuple) for r in rows) == 1 and any(
                H.find_time(after := _tokens(text[m.end() - 1:].split(",")[0]), H.find_date(after, local_now)[1]) for m in REFUSED.finditer(text))
            out += [(*r, refused) for r in rows]
        return out[::-1]

    def _hour(self, mt: time | None, kept: time | None) -> tuple[time | None, str | None]:
        local_now = H.to_local(self.now)
        for n, toks, t, half, used, refused in self._hours(local_now):
            older = n < len(self.parts) - 1
            supported = bool(mt) and _hour_supported(mt, toks, used, local_now)
            if older and kept:
                return (mt if supported else kept), None
            if refused and (t or supported):
                return None, H.HOUR_QUESTION
            if isinstance(t, tuple):
                # the model's reading wins when the words support it; a said morning or evening is read by the rules
                if supported and (t[0] % 12 != mt.hour % 12 or t[1] != mt.minute):
                    return mt, None
                return time(*t), None
            if isinstance(t, str):
                if supported and not ("בשבע" in t and not half):  # seven, with no morning or evening, is truly ambiguous
                    return mt, None
                return None, t
            if supported:
                return mt, None
        if kept:
            return kept, None
        return None, H.HOUR_QUESTION

    def remember(self):
        """The model gave no date or hour: what the latest words say is still kept ("מחר" survives a cut call until the hour is said)."""
        local_now = H.to_local(self.now)
        if self.parts and any(w in toks for toks in self.parts[-1] for w in ("בבוקר", "בערב", "בלילה", 'אחה"צ')):
            self.at = self._hour(None, None)[0] or self.at
        for toks in self.parts[-1] if self.parts else []:
            d, used = H.find_date(toks, local_now)
            skip = _from_hour(toks)
            t = H.find_time(toks, used | skip)
            if t is None and skip and (new := toks[max(skip) + 1:]):  # "לאחת עשרה": the new hour
                t = H.find_time(["ב" + new[0][1:], *new[1:]])
            self.day = d or self.day
            self.at = time(*t) if isinstance(t, tuple) else self.at

    def when(self, date_s: str | None, time_s: str | None) -> tuple[str | None, str | None]:
        """The model's "YYYY-MM-DD" and "HH:MM" (either may be missing), checked against the words -> (UTC ISO, None) or (None, the one
        question). self.day and self.at hold what is already known, and what is understood now."""
        try:
            md = date.fromisoformat(date_s) if date_s else None
        except ValueError:
            md = None
        try:
            mt = time.fromisoformat(time_s).replace(second=0, microsecond=0, tzinfo=None) if time_s else None
        except ValueError:
            mt = None
        local_now = H.to_local(self.now)
        day = self._day(md, self.day, bool(date_s) and self.tried.get("starts_at") == date_s)
        at, question = self._hour(mt, self.at)
        self.day, self.at = day, at
        latest = self.tokens[-1] if self.tokens else []
        if day is None:
            if {"אתמול", "שלשום", "מאתמול"} & set(latest):
                return None, f"{PAST}: זה היה לפני היום. {DATE_QUESTION}"
            return None, DATE_QUESTION
        if day < local_now.date():
            self.day = None
            return None, f"{PAST}: הבנתי {day_he(day)}. {DATE_QUESTION}"
        if (day - local_now.date()).days > 300 and day != self.asked_far and not any(str(day.year) in t or "אלפיים" in t for t in self.turns):
            self.day = None  # "31 בדצמבר" said in January: never jump almost a year without saying so
            return None, f"{day_he(day)} זה בעוד כמעט שנה. אם התאריך כבר עבר, אמרו תאריך אחר; ואם התכוונתם אליו, אמרו גם את השנה."
        if at is None:
            return None, f"{day_he(day)}. {question}"
        if at.hour < 6 and not self.sure:
            return None, f"{day_he(day)} ב-{at:%H:%M} בלילה, בטוח?"
        for toks in self.parts[-1] if self.parts else []:
            ev = _date_evidence(toks, local_now)
            if ev and ev["explicit"] and ev["weekdays"] and day.weekday() not in ev["weekdays"]:
                other = " או ".join(f"יום {DAY_NAMES[w]}" for w in sorted(ev["weekdays"]))
                self.day = None
                return None, f"{day_he(day)} הוא לא {other}. לאיזה תאריך התכוונתם?"
        utc = H.from_local(datetime.combine(day, at))
        if utc is None or utc <= self.now:
            self.at = None
            return None, f"{PAST}: הבנתי {day_he(day)} ב-{at:%H:%M}. מתי לקבוע?"
        return utc.isoformat(), None


def phone_ok(v: str) -> bool:
    return il_phone(v) is not None
