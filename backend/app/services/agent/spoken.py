"""What the model may put in a proposal: only what was really said (in any of the professional's turns) or what the item already holds.
A number, a date or a phone the model made up comes back as None, and the server asks for it. Pure functions."""
import re
from datetime import datetime, time
from decimal import Decimal, InvalidOperation

from app.agents import hebrew as H
from app.agents.extract import phone as il_phone


# a self-correction inside one utterance: what follows replaces what came before
CORRECTION = re.compile(r"(?<![א-ת])(?:או ליתר דיוק|ליתר דיוק|לא|סליחה|בעצם|רגע|תיקון)(?![א-ת])")
REFUSED = re.compile(r"(?<![א-ת])לא[ \t]+ב(?=[א-ת0-9-])")  # "לא בעשר": no comma, so it refuses the hour rather than corrects it
HALF = ("בבוקר", "בערב", 'אחה"צ')


def variants(t: str) -> set:
    """H.term_variants, plus two joined prefixes on a name ("ולמשה")."""
    return set(H.term_variants(t)) | (set(H.term_variants(t[2:])) if t[:2] in ("ול", "וב", "ומ", "וש", "וה") and len(t) > 3 else set())


def _tokens(text: str) -> list[str]:
    return [w[1:] if w in ("למחר", "למחרתיים", "להיום") else w for w in H.tokens(text)]


class Said:
    def __init__(self, turns: list[str], now: datetime):
        self.now = now
        self.turns = turns
        self.day = None  # the day last understood; an open item keeps it, so "tomorrow" survives a cut call until the hour is said
        self.tokens = [_tokens(t) for t in turns]
        self.parts = [[_tokens(p) for p in CORRECTION.split(t)] for t in turns]  # each turn, cut where it was corrected
        self.words = {v for toks in self.tokens for t in toks for v in variants(t)}
        self.phones = []
        for t, toks in zip(turns, self.tokens):  # digits as typed by the transcription, then digit words: "מהשיטה 11, 052-..." must not merge
            written = [p for m in re.findall(r"(?<![0-9])0[0-9]{1,2}[- ]?[0-9]{3}[- ]?[0-9]{4}(?![0-9])", t) if (p := il_phone(m))]
            self.phones += written or [p for p in [H.phone_from_speech(toks)] if p]
        self.amounts = {a["value"] for toks in self.tokens for a in H.amounts(toks) if a["value"] is not None}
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

    def name(self, v: str) -> str | None:
        """Every word of a name was said (a one-letter prefix is allowed: "לדנה")."""
        toks = H.tokens(v)
        return v if toks and all(t in self.words for t in toks) else None

    def phone(self, v: str) -> str | None:
        digits = re.sub(r"\D", "", v or "")
        for p in reversed(self.phones):
            if re.sub(r"\D", "", p) == digits:
                return self.fixed_phones.get(p, p)
        return self.phones[-1] if self.phones else None  # the digits come from what was said, never from the model

    def email(self, v: str) -> str | None:
        from app.api.ai import spoken_email
        return v if any(v.lower() in (spoken_email(t) or "").lower() or v.lower() in t.lower() for t in self.turns) else None

    def amount(self, v) -> str | None:
        try:
            d = Decimal(str(v))
        except InvalidOperation:
            return None
        d = self.fixed_amounts.get(d) or d
        return f"{d:.2f}" if d > 0 and d in self.amounts else None

    def number(self, v) -> int | None:
        return int(v) if isinstance(v, int) and Decimal(v) in self.numbers else None

    def find_day(self):
        """The latest day said, kept for the open item (self.day)."""
        local_now = H.to_local(self.now)
        for turn in self.parts:
            for toks in turn:
                self.day = H.find_date(toks, local_now)[0] or self.day

    def when(self, v: str) -> tuple[str | None, str | None]:
        """A local "YYYY-MM-DDTHH:MM" -> (UTC ISO, None) or (None, the one question). The rules' own reading of the words wins over the model's."""
        try:
            model = datetime.fromisoformat(v)
        except ValueError:
            return None, "מתי? צריך יום ושעה."
        local_now = H.to_local(self.now)
        day = at = None
        refused = False
        for text, turn in zip(self.turns, self.parts):  # the latest words that say it win
            timed, half = 0, []
            for toks in turn:
                d, used = H.find_date(toks, local_now)
                day = d or day
                own = [w for w in HALF if w in toks]
                t = H.find_time(toks if own else toks + half, used)  # "בשמונה בערב, בעצם בתשע" stays in the evening
                half = own or half
                if isinstance(t, tuple):
                    at, timed, refused = time(*t), timed + 1, False
                elif isinstance(t, str) and d:
                    at = None
            if timed == 1 and REFUSED.search(text):
                refused = True
        if refused:
            return None, H.HOUR_QUESTION
        day = day or self.day
        if day is None or day < local_now.date():
            return None, H.DAY_QUESTION
        self.day = day
        if at is None:
            h = model.hour
            if not ({Decimal(h), Decimal(h % 12 or 12)} & self.numbers):
                return None, H.HOUR_QUESTION
            at = model.time().replace(second=0, microsecond=0)
        utc = H.from_local(datetime.combine(day, at))
        if utc is None or utc <= self.now:
            return None, "המועד כבר עבר. מתי לקבוע?"
        return utc.isoformat(), None


def phone_ok(v: str) -> bool:
    return il_phone(v) is not None
