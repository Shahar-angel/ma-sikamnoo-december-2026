"""One Hebrew recording of the business details: name, business name and phone, in one breath and in any order. Pure functions, no I/O.
What was not said stays out: nothing is invented. The e-mail is not read here: it has its own field and its own English recording."""
import re

from app.agents import hebrew as H

_NAME = r"(?:קוראים לי|שמי|השם שלי הוא|השם שלי|שם איש הקשר(?: הוא)?|איש הקשר(?: הוא)?)"
_BIZ = r"(?:ו?שם העסק(?: שלי)?(?: הוא)?|ו?העסק(?: שלי)?(?: נקרא| הוא)?|יש לי עסק(?: בשם| שנקרא)?)"
_TEL = r"(?:ו?ה?(?:טלפון|נייד|פלאפון)(?: שלי)?(?: הוא)?|ו?המספר(?: שלי)?(?: הוא)?)"
_MARK = re.compile(rf"(?<![א-ת])(?:{_NAME}|{_BIZ}|{_TEL})(?![א-ת])")
# words that begin a business name: a person is rarely called by them
_TRADE = re.compile(r"^ו?ה?(?:אינסטלציה|אינסטלטור|חשמל|חשמלאות|שיפוצים|שיפוצניק|צבעות|מיזוג|מזגנים|נגרות|נגרית|מסגרות|מסגריית|גינון|שירותי|שרותי|עבודות|"
                    r"התקנות|איטום|ריצוף|אלומיניום|ניקיון|הובלות|מנעולנות|זגגות|טכנאות|מטבחי|ביוב|גבס|קבלנות|מערכות|פתרונות)$")
_FILLER = {"אה", "אמ", "אז", "כן", "שלום", "היי", "ו", "הוא", "היא", "זה", "הפרטים", "שלי"}
_HE = re.compile(r"^[֐-׿'\"\- ]+$")


_FIX = r"(?<![א-ת])(?:לא רגע|רגע לא|סליחה|התכוונתי|אופס)(?![א-ת])"  # what follows replaces what came before (hebrew.CORRECTION)


def _digits(w: str) -> bool:
    return w in H.DIGIT_WORDS or any(c.isdigit() for c in w)


def profile_parts(text: str) -> dict[str, str]:
    """{full_name, business_name}, only what was said. The phone is read by the caller."""
    said = re.sub(rf"{_FIX}[\s,]*(?=\d|(?:{'|'.join(H.DIGIT_WORDS)})(?![א-ת]))", "\n", text.replace("״", '"'))  # a corrected number: nothing of the name changes
    t = _MARK.sub(lambda m: f"\n{m.group(0)}", said)
    name = biz = None
    free = []
    for seg in re.split(r"[,;:\n…!?]|\.(?!\d)", t):
        seg = seg.strip()
        m = _MARK.match(seg)
        fixed = [p for p in re.split(_FIX, seg[m.end():] if m else seg) if p.strip()]
        words = [w for w in fixed[-1].split() if w not in _FILLER] if fixed else []
        # digits end the words of a name or a business
        cut = next((i for i, w in enumerate(words) if _digits(w) and (i + 1 >= len(words) or _digits(words[i + 1]))), len(words))
        words, tail = words[:cut], [w for w in words[cut:] if not _digits(w)]
        if tail:
            free.append(tail)
        if not words or not _HE.match(" ".join(words)) or (m and re.fullmatch(_TEL, m.group(0))):
            if m and re.fullmatch(_TEL, m.group(0)) and words:
                free.append(words)
            continue
        trade = next((i for i, w in enumerate(words) if _TRADE.match(w)), None)
        if m and re.fullmatch(_BIZ, m.group(0)):
            biz = " ".join(words[:8])
        elif m:  # "קוראים לי יוסי כהן אינסטלציה כהן": the name, then the business
            name = " ".join(words[:trade or 4])
            if trade:
                biz = biz or " ".join(words[trade:])
        elif trade is not None and trade >= 2:
            name, biz = name or " ".join(words[:trade]), biz or " ".join(words[trade:])
        elif trade is not None:
            biz = biz or " ".join(words)
        else:
            free.append(words)
    for words in free:
        said = " ".join(w for w in words if w not in _FILLER).removeprefix("אני ")
        if not said or not _HE.match(said) or "אבחון" in said:
            continue
        if said.startswith("מ") and _TRADE.match(said.split()[0][1:]):  # "אני מאינסטלציה כהן"
            biz = biz or said[1:]
        elif not name and len(said.split()) <= 3:
            name = said
        elif not biz and said != name and len(said.split()) <= 8:
            biz = said
    return {k: v[:120] for k, v in (("full_name", name), ("business_name", biz)) if v}
