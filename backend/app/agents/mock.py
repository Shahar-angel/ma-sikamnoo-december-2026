"""Deterministic stand-in for the real model (stage 6). Every output says "engine": "mock".
It never invents a price: an amount appears only when it is literally in the input text."""
import re
from datetime import datetime
from decimal import Decimal

from app.agents import hebrew as H
from app.agents import opening as O

NUM = r"(?<![\d,])(\d{1,10}(?:,\d{3}){0,3}(?:\.\d{1,2})?)(?![\d,])"  # bounded, so a long run of digits cannot make the match slow
AMOUNT = re.compile(r"(?:₪\s*" + NUM + r"|" + NUM + r"\s*(?:₪|ש\"ח|ש״ח|שקלים|שקל))")
ADDRESS = re.compile(r"(?:כתובת|ברחוב)[: ]\s*([^\n,.]{3,100})")
CUSTOMER = re.compile(r"לקוח(?:ה)?[: ]\s*([^\n,.]{2,60})")
PHONE = re.compile(r"\b0\d{1,2}-?\d{7}\b")
DIAG_OFF = re.compile(r"(?:לא|בלי|ללא)\s+(?:עושה|עושים|מבצע|נותן|צריך|עובד עם)?\s*(?:ביקורי\s+|ביקור\s+|בדיקות\s+|בדיקת\s+)?אבחון")
DIAG_ON = re.compile(r"(?:עושה|עושים|מבצע|נותן|עם|כולל)\s+(?:ביקורי\s+|ביקור\s+|בדיקות\s+|בדיקת\s+)?אבחון|אבחון\s+(?:כן|פעיל|דלוק)")
NAME_SAID = re.compile(r"(?<![֐-׿])(?:קוראים לי|שמי|השם שלי הוא|השם שלי)\s+([^\n,.]{2,60})")
DISCLAIMER = "הצעה בלבד. בעל המקצוע מחליט ומאשר."


def lab(value, source):
    return {"value": value, "source": source}


def amounts(text: str) -> list[dict]:
    """Only what is written in the text, as written."""
    out = []
    for m in AMOUNT.finditer(text):
        raw = (m.group(1) or m.group(2)).replace(",", "")
        out.append({"value": str(Decimal(raw).quantize(Decimal("0.01"))), "quote": m.group(0), "source": "original"})
    return out


def words(text: str) -> set[str]:
    return {w for w in re.findall(r"\w+", text) if len(w) >= 3}


KIND = {"חלק": "part", "חלקים": "part", "חומר": "part", "חומרים": "part", "עבודה": "labor", "שונות": "other"}
LABEL = {"part": "חלק", "labor": "עבודה", "other": "אחר"}
VAT_ASK = 'הסכומים כוללים מע"מ. מה הסכומים לפני מע"מ?'
CLAUSE = re.compile(r"[,;\n…]|\.(?!\d)")
HE = re.compile(r"^[֐-׿'\" ]+$")
ASKING = {"מה", "מי", "איפה", "כמה", "תראה", "תראי", "הראה"}
INTENTS = {k: re.compile(p) for k, p in (
    ("history", r"היסטוריה|היסטוריית|כל העבודות|מה עשיתי אצל"),
    ("period_sum", r"כמה גביתי|כמה (?:שילם|שילמה)|סכום"),
    ("last_job", r"בפעם הקודמת|העבודה האחרונה"))}
STOP = {"סיימתי", "סיימנו", "גמרתי", "הסתיימה", "העבודה הסתיימה", "סיימתי את העבודה"}


def iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:00Z")


def money(v) -> str:
    return str(Decimal(v).quantize(Decimal("0.01")))


def clauses(text: str) -> list[str]:
    return [c.strip() for c in CLAUSE.split(text) if c.strip()]


def vat_flag(toks) -> tuple[bool, str, bool]:
    """(add_vat, source, included): VAT is added unless the text says it is not; the source says which."""
    f = H.vat(toks)
    return f != "none", "ai_inference" if f is None else "original", f == "included"


NOISE = {"יאללה", "תכתוב", "תכתבי", "תרשום", "רשום", "בבקשה", "אז", "אה", "נו", "כאילו", "תוסיף", "רגע", "טוב", "סבבה", "אוקיי", "אני", "זה", "זאת", "יש", "לי", "גם", "צריך", "צריכים", "להחליף", "להתקין", "לתקן", "להוסיף", "תחליף",
         "הוספנו", "הוסיף", "קנינו", "עלה", "עלו", "עולה", "עולים", "המחיר", "מחיר", "סכום", "בסך", "שילמתי", "שולם", "היה", "היו", "ככה", "בערך", "תכלס", "אחרי", "זהו", "וזהו"}
GLUE = {"ב", "-", "על", "ו", "עוד", "וגם", "פלוס", "+", "של", "ל", "עבור", "ועוד", "ה", "אחד", "אחת", "שקל", "שקלים", "₪", 'ש"ח', "שח", "כל", "מע\"מ", "כולל", "בלי", "ללא", "פטור", "לפני", "סך", "הכל", "סה\"כ", "ליחידה", "יחידה", "כ", "את", "עם", *NOISE}
BREAK = {",", ";", ".", "?", "!", "…", "ו", ":"}
LABOR = {"עבודה", "התקנה", "תיקון", "החלפה", "פירוק", "טיפול", "שעת", "שעות", "ביקור", "הרכבה", "עבודות", "תיקונים", "נסיעה"}
MONTHS = {"ינואר", "פברואר", "מרץ", "אפריל", "מאי", "יוני", "יולי", "אוגוסט", "ספטמבר", "אוקטובר", "נובמבר", "דצמבר", "בינואר", "בפברואר", "במרץ", "באפריל", "במאי", "ביוני", "ביולי", "באוגוסט", "בספטמבר", "באוקטובר", "בנובמבר", "בדצמבר"}
UNIT = {"ב", "כל", "ליחידה", "יחידה", "אחד", "אחת", "-"}


def _segments(toks):
    """The words between two amounts, split at commas and "ו"; noise and glue words are dropped; an empty piece disappears."""
    out, cur = [], []
    for t in toks:
        if t in BREAK:
            out.append(cur); cur = []
        elif t not in GLUE and t not in H.CURRENCY:
            cur.append(t)
    out.append(cur)
    return [x for x in out if x]


def _key(desc):
    w = desc.split()[0] if desc else ""
    return (w[1:] if w.startswith("ה") and len(w) > 3 else w) if len(desc.split()) == 1 else desc


def _strip(toks):
    """A self-correction is dropped: "250 לא 200" keeps 250; "מאה, לא רגע, מאה וחמישים" keeps the last."""
    keep = [True] * len(toks)
    for i, t in enumerate(toks):  # "250 לא 200": the first stands; "מאה לא רגע מאה וחמישים": the last stands
        if t != "לא":
            continue
        j = i + 2 if i + 1 < len(toks) and toks[i + 1] == "רגע" else i + 1
        later = [a for a in H.amounts(toks) if a["start"] == j]
        before = [a for a in H.amounts(toks) if a["end"] == i or (i and toks[i - 1] == "," and a["end"] == i - 1)]
        if later and before:
            drop = before[0] if j == i + 2 else later[0]
            for k in list(range(i, j)) + list(range(drop["start"], drop["end"])):
                keep[k] = False
    return [t for t, k in zip(toks, keep) if k]


def correct(prev, toks, new):
    """The owner's correction sentence applied to the items already on the sheet (the rules' version of re-asking the model with the previous result):
    new items replace the same-named ones or are added; "הברז 250" with one price changes the price of the one item it names."""
    prev = [dict(i) for i in prev]
    if new:
        for n in new:
            hit = next((p for p in prev if _key(p["description"]) == _key(n["description"])), None)
            if hit is None:
                prev.append(n)
            elif n["amount"] is not None:
                hit["amount"] = n["amount"]
        return prev
    toks = _strip(toks)
    amts = [a for a in H.amounts(toks) if a["value"] is not None]
    words = {t.removeprefix("ה") for t in toks}
    hit = [p for p in prev if _key(p["description"]).removeprefix("ה") in words or any(w in words for w in p["description"].split())]
    if len(amts) != 1 or len(hit) > 1:
        return None
    if not hit:  # a new thing with its price: "תוסיף עוד אטם 30"
        a = amts[0]
        name = [w for w in _segments(toks[:a["start"]] + toks[a["end"]:])[:1] for w in w][:3]
        if not name:
            return None
        return prev + [{"kind": "labor" if set(name) & LABOR else "part", "description": " ".join(name), "amount": money(a["value"]), "source": "ai_extracted"}]
    hit[0]["amount"] = money(amts[0]["value"])
    return prev


def free_items(toks: list[str]):
    """Items from the amounts and the words next to them, in any order and any phrasing: "ברז 200 עבודה 100", "ברז ב-200 ועבודה 100", "200 על ברז ו-100 עבודה",
    "אטם 30, סיפון 120", "2 אטמים ב-30" (a quantity: 60), "ברז, עבודה 100" (ברז has no price yet: amount null for the owner to fill in, never invented),
    and a correction at the end: "הברז 250 לא 200" (250) or "מאה, לא רגע, מאה וחמישים" (the last). Words before the first price mean each name comes
    BEFORE its price; none means it follows it. Returns (items, None, None), or None when the kind-word parser should answer (one plain price, a name or price missing)."""
    toks = [x for t in toks for x in (("ו", t[1:]) if t[0] == "ו" and len(t) > 3 and not t[1].isdigit() and H.norm(t[1:]) not in H.W else (t,))]
    toks = _strip(toks)
    found = [a for a in H.amounts(toks) if a["value"] is not None
             and not (a["end"] < len(toks) and toks[a["end"]].removeprefix("ב") in MONTHS)]  # "ב-8 בדצמבר" is a date, not a price
    if not found or any(a["value"] is None for a in H.amounts(toks) if toks[a["start"]][0].isdigit()):
        return None
    merged, k = [], 0
    while k < len(found):  # a quantity: "2 אטמים ב-30"
        a, b = found[k], found[k + 1] if k + 1 < len(found) else None
        mid = toks[a["end"]:b["start"]] if b else []
        words = [w for w in mid if w not in UNIT and w not in H.CURRENCY]
        if b and 2 <= a["value"] <= 99 and 1 <= len(words) <= 2 and set(mid) & UNIT and not a["currency"] and not (set(words) & BREAK):
            merged.append({**b, "value": a["value"] * b["value"], "start": a["start"], "desc": f"{int(a['value'])} {' '.join(words)}"}); k += 2
        else:
            if toks[a["start"]][0].isdigit() or a["value"] >= 20 or a["currency"]:  # a small number WORD ("שני") that is no quantity is just a word
                merged.append(a)
            k += 1
    plain = [a for a in merged if "desc" not in a]
    if not plain and len(merged) < 1:
        return None
    prev = 0
    name_first = False
    if plain:
        before = max([m["end"] for m in merged if m["end"] <= plain[0]["start"]] or [0])
        name_first = bool(_segments(toks[before:plain[0]["start"]]))
    items, prev = [], 0
    def add(words, amount):
        words = [w[1:] if w.startswith("ה") and len(w) > 3 and w not in LABOR else w for w in words]
        desc = " ".join(words[-3:] if name_first else words[:3])[:200]
        kind = "labor" if set(words) & LABOR else "other" if "שונות" in words else "part"
        items.append({"kind": kind, "description": desc, "amount": money(amount) if amount is not None else None, "source": "ai_extracted"})
    for n, a in enumerate(merged):
        nxt = merged[n + 1]["start"] if n + 1 < len(merged) else len(toks)
        if "desc" in a:
            items.append({"kind": "part", "description": a["desc"], "amount": money(a["value"]), "source": "ai_extracted"})
        elif name_first:
            segs = _segments(toks[prev:a["start"]])
            if not segs:  # "סיפון 45 ו-150 על ההתקנה": this price names its thing after it
                run = []
                j = a["end"]
                while j < nxt and toks[j] not in BREAK and (toks[j] in GLUE or toks[j] in H.CURRENCY or not run or True):
                    if toks[j] not in GLUE and toks[j] not in H.CURRENCY:
                        run.append(toks[j])
                    elif run:
                        break
                    j += 1
                if not run:
                    return None
                add(run, a["value"])
                prev = j
                continue
            for sg in segs[:-1]:
                add(sg, None)
            add(segs[-1], a["value"])
        else:
            segs = _segments(toks[a["end"]:nxt])
            if not segs:
                return None
            add(segs[0], a["value"])
            for sg in segs[1:]:
                add(sg, None)
        prev = a["end"]
    if name_first:
        for sg in _segments(toks[prev:]):
            add(sg, None)
    out = []
    for it in items:  # the same thing said again is a correction: the later price replaces the earlier one
        i = next((x for x in out if _key(x["description"]) == _key(it["description"])), None)
        if i is None:
            out.append(it)
        elif it["amount"] is not None:
            i["amount"] = it["amount"]
    if sum(i["amount"] is not None for i in out) < 2 and not any("desc" in a for a in merged):  # one plain price: the kind-word parser answers (noise never becomes unpriced rows)
        return None
    return out, None, None


def parse_items(toks: list[str]):
    """-> (items, overrun_cap, question). Each kind word (חלק / עבודה / אחר) and "חריגה" starts a segment that ends at the next one or at a full stop;
    the segment's number is its amount. A kind without a number is unknown only when the text says so, otherwise a question."""
    stops = [i for i, t in enumerate(toks) if t in (".", "?", "!", "…")] + [len(toks)]
    anchors = [i for i, t in enumerate(toks) if t in KIND or t == "חריגה"]
    items, cap, ask = [], None, None
    if "חריגה" not in toks:  # a price next to a free name ("ברז 200 עבודה 100"): the kind words alone would drop it
        free = free_items(toks)
        if free is not None:
            return free
    for n, i in enumerate(anchors):
        end = min([a for a in anchors[n + 1:]] + [x for x in stops if x > i])
        seg = toks[i + 1:end]
        found = H.amounts(seg)
        known = [a for a in found if a["value"] is not None]
        label = "חריגה" if toks[i] == "חריגה" else LABEL[KIND[toks[i]]]
        if found and not known:
            ask = ask or f"לא הבנתי את הסכום של {label}. מה הסכום?"
        elif toks[i] == "חריגה":
            cap = known[0]["value"] if known else None
            ask = ask or (None if known else "עד כמה החריגה?")
        elif known:
            items.append({"kind": KIND[toks[i]], "description": label, "amount": money(known[0]["value"]), "source": "ai_extracted"})
        elif "לא" in seg and ("ידוע" in seg or "יודע" in seg):
            items.append({"kind": KIND[toks[i]], "description": label, "amount": None, "source": "ai_extracted"})
        else:
            ask = ask or f"מה הסכום של {label}?"
    return items, cap, ask


def first(rx, text):
    m = rx.search(text)
    return (m.group(1) if rx.groups else m.group(0)).strip() if m else None


class MockEngine:
    name = "mock"

    async def run(self, task: str, data: dict) -> dict:
        step = self._draft if task in ("message", "approval_request", "completion_summary") else getattr(self, "_" + task)
        conf, question, out = step(data)
        return {"engine": self.name, "confidence": conf, "question": question, "data": out}

    def _propose_work_order(self, d):
        """The opening sentence -> every field it names (see agents/opening.py). Time + price = the work visit and a draft estimate;
        "אבחון" = the diagnosis visit; a time with no price and no "אבחון" is ONE question."""
        text, now = d["text"], d.get("now")
        conf = round(min(0.9, 0.2 + 0.05 * len(text.split())), 2)  # a few words is not enough to propose a job
        o = O.parse(text, now)
        toks = o["tokens"]
        diagnosis = work = ask = vk = None
        items, add, src = o["items"], o["add_vat"], o["vat_source"]
        generic = bool(O.VISIT_WORD.search(text)) and not o["work_marker"] and not (items and o["when"])  # "פגישה" alone = a diagnosis visit
        if o["vat_included"] and o["money"]:
            items, ask = [], VAT_ASK
            o["fee"] = None
        if o["diag_at"] or generic:
            if o["when"] is None:
                vk = "diagnosis"  # the kind survives without a time
                ask = ask or o["when_ask"] or "מתי לקבוע את האבחון?"
            elif not o["vat_included"]:
                fee = o["fee"]
                diagnosis = {"kind": "diagnosis", "starts_at": iso(o["when"]), "local": H.to_local(o["when"]).strftime("%d.%m.%Y %H:%M"),
                             "net_amount": money(fee[2]) if fee else None, "add_vat": bool(fee) and add, "add_vat_source": src if fee else "ai_inference", "source": "ai_extracted"}
        elif o["when"] is not None:
            if items or o["work_marker"]:
                work = {"kind": "work", "starts_at": iso(o["when"]), "local": H.to_local(o["when"]).strftime("%d.%m.%Y %H:%M"), "source": "ai_extracted"}
            elif not ask:
                return 0.3, O.KIND_ASK, {}
        else:
            vk = "work" if o["work_marker"] else None
            ask = ask or o["when_ask"]
        if not items:
            add, src = False, "ai_inference"
        spoken = [{"value": money(a["value"]), "quote": " ".join(toks[a["start"]:a["end"] + 1])[:60], "source": "original"}
                  for a in H.amounts(toks) if a["currency"] and a["value"] is not None and not toks[a["start"]][0].isdigit()]
        ask = ask or (None if o["title"] else "מה הבעיה?")
        return conf, "תארו במשפט או שניים מה הבעיה, באיזו כתובת ומי הלקוח", {
            "title": lab(o["title"], "ai_extracted"), "description": lab(text, "original"),
            "address": lab(o["address"], "ai_extracted"), "customer_name": lab(o["name"], "ai_extracted"),
            "customer_phone": lab(o["phone"], "ai_extracted"), "amounts_mentioned": (amounts(text) + spoken)[:20],
            "diagnosis": diagnosis, "work": work, "visit_kind": vk, "items": items, "add_vat": add, "add_vat_source": src, "question": ask}

    def _visit(self, d):
        """"קבע אבחון לאלדד ביום שלישי בעשר": the kind (אבחון = diagnosis, else work), the name after ל / אצל / עם, and the time."""
        text, toks = d["text"], H.tokens(d["text"])
        kind = "diagnosis" if any("אבחן" in t or "אבחון" in t for t in toks) else "work"
        name, SKIP = None, {"למחר", "למחרתיים", "לבוקר", "לערב", "לצהריים", "להיום", "לקבוע", "לבצע", "ללקוח", "ללקוחה", "לפגישה", "לביקור", "לאבחון", "לעבודה"}
        for i, t in enumerate(toks):
            if name:
                break
            if t in ("אצל", "עם", "ללקוח", "ללקוחה", "לקוח", "לקוחה") and i + 1 < len(toks) and O.okname(toks[i + 1]):
                name = toks[i + 1:i + 3] if i + 2 < len(toks) and O.okname(toks[i + 2]) else toks[i + 1:i + 2]
            elif len(t) >= 4 and t[0] == "ל" and t not in SKIP and t[1:] not in O.WEEK and O.okname(t[1:]):
                name = [t[1:]] + (toks[i + 1:i + 2] if i + 1 < len(toks) and O.okname(toks[i + 1]) else [])
        if not name:
            return 0.3, "לאיזה לקוח לקבוע? למשל: קבע אבחון לאלדד ביום שלישי בעשר", {}
        o = O.parse(text, d["now"])  # the opening parser's date and time ("8 בדצמבר", "12.12", "ביום שלישי בעשר")
        when, ask = o["when"], o["when_ask"]
        if when is None:
            return 0.3, ask or "מתי לקבוע?", {}
        return 0.9, None, {"query": " ".join(name)[:60], "kind": kind, "starts_at": iso(when), "local": H.to_local(when).strftime("%d.%m.%Y %H:%M"), "candidates": [], "question": None}

    def _estimate(self, d):
        toks = H.tokens(d["text"])
        items, cap, ask = parse_items(toks)
        if d.get("previous"):  # a correction of the rows on the sheet
            items, ask = correct(d["previous"], toks, items) or items, None
        add, src, included = vat_flag(toks)
        when, wask = None, None
        if {"עכשיו", "מיד"} & set(toks) or "באותו" in toks:
            when = {"mode": "now", "starts_at": None, "local": None}
        else:
            at, wask = H.parse_when(d["text"], d["now"])
            if at:
                when = {"mode": "datetime", "starts_at": iso(at), "local": H.to_local(at).strftime("%d.%m.%Y %H:%M")}
        finding = first(re.compile(r"אבחנתי[:.,\s]+([^.,\n]{3,200})"), d["text"])
        question = (VAT_ASK if included else ask) or (None if not items else wask or (None if when else "מתי מתקנים?"))
        if not items or included or ask:
            return 0.3, question or "מה החלקים והעבודה, ומה הסכום של כל אחד?", {}
        return 0.9, None, {"items": items, "add_vat": add, "add_vat_source": src, "overrun_cap": money(cap) if cap else None,
                            "finding": lab(finding, "ai_extracted") if finding else None, "when": when, "question": question}

    def _change(self, d):
        toks = H.tokens(d["text"])
        items, _, ask = parse_items(toks)
        if d.get("previous"):  # a correction of the rows on the sheet
            items, ask = correct(d["previous"], toks, items) or items, None
        add, src, included = vat_flag(toks)
        found = H.amounts(toks)
        known = [a for a in found if a["value"] is not None]
        if included:
            return 0.3, VAT_ASK, {}
        if ask or (items and all(i["amount"] is None for i in items)):
            return 0.3, ask or "בתוספת צריך סכום. מה הסכום?", {}
        if not items and (len(known) != 1 or len(found) != 1):
            return 0.3, "מה סכום התוספת לפני מע\"מ?" if not found else "יש כמה סכומים. מה סכום התוספת?", {}
        desc = ", ".join(i["description"] for i in items) if items else ", ".join(c for c in clauses(d["text"]) if not H.amounts(H.tokens(c))) or d["text"].strip()
        return 0.9, None, {"description": desc[:2000], "net_amount": None if items else money(known[0]["value"]), "items": items or None,
                           "add_vat": add, "add_vat_source": src}

    def _reschedule(self, d):
        late = H.parse_delay(d["text"])
        if late:
            return 0.9, None, {"delay_minutes": late, "starts_at": None}
        at, ask = H.parse_when(d["text"], d["now"])
        if at is None:
            return 0.3, ask or "בכמה זמן להזיז, או למועד איזה?", {}
        return 0.9, None, {"delay_minutes": None, "starts_at": iso(at)}

    def _completion(self, d):
        parts = [c for c in clauses(d["text"]) if c not in STOP]
        if not parts:
            return 0.3, "מה נעשה בעבודה?", {}
        lines = [parts[0]] + ([", ".join(parts[1:])] if parts[1:] else [])
        return 0.9, None, {"lines": lines, "text": "\n".join(lines), "source": "ai_extracted"}

    def _lookup(self, d):
        text = d["text"].strip()
        intent, ask = self._intent(text)
        if ask:
            return 0.3, ask, {}
        if intent == "last_job":
            text = re.sub(r"בפעם הקודמת", " ", text)  # "מה עשיתי אצל משה בפעם הקודמת?": the name is what follows "אצל"
        span, ask, text = H.period(text, d["now"]) if d.get("now") else (None, None, text)
        text = text.strip()
        if ask or (intent == "period_sum" and span is None):
            return 0.3, ask or H.PERIOD_ASK, {}
        phone = first(PHONE, text) or H.phone_from_speech(H.tokens(text))
        m = re.search(r"(?<![֐-׿])(?:אצל|עם|של|על)\s+([֐-׿][֐-׿'\" ]{1,40}?)\s*[?.!,]*$", text)
        m = m or intent == "period_sum" and re.search(r"(?:גביתי\s+מ|(?:שילם|שילמה)\s+(?:לי\s+)?)([֐-׿][֐-׿'\" ]{1,40}?)\s*[?.!,]*$", text)
        name = re.sub(r"^(?:הלקוחה|הלקוח|לקוחה|לקוח)\s+", "", m.group(1)) if m else text.rstrip("?.! ") if len(text.split()) <= 3 and HE.match(text.rstrip("?.! ")) and text.split()[0] not in ASKING else None
        if not name and not phone:  # general phrasing ("תביא לי את הלקוח לחמי", "הלקוח מהגפן 5"): what is left after the filler words
            left = H.query_terms(text)
            name = " ".join(left) if 1 <= len(left) <= 4 else None
        query = phone or name
        if not query or len(query) < 2:
            return 0.3, "אצל איזה לקוח?", {}
        out = {"query": query[:60], "source": "ai_extracted", "intent": intent}
        if span and intent != "status":
            out["period"] = {"from": iso(span[0]), "to": iso(span[1])}
        return 0.9, None, out

    def _profile(self, d):
        """"קוראים לי יוסי כהן, אינסטלציה כהן, 050-1234567": the name, the business (a clause that is neither the name nor the phone) and the phone.
        What was not said stays null; nothing is invented."""
        text = d["text"].strip()
        parts = clauses(text)
        m = NAME_SAID.search(text)
        name = m.group(1).strip() if m else None
        if name and (H.correction_at(H.tokens(name)) or any(c.isdigit() for c in name)):
            name = H.person_from_speech(name)[0]  # "גילי 050… לא רגע 052…": the name only, after the correction
        phone = (PHONE.findall(text) or [None])[-1] or H.phone_from_speech(H.tokens(text))  # the last number said wins
        digits = lambda c: any(t in H.DIGIT_WORDS or t.isdigit() for t in H.tokens(c))
        rest = [c for c in parts if not NAME_SAID.search(c) and not digits(c) and not (DIAG_OFF.search(c) or DIAG_ON.search(c))]
        if not name and len(parts) > 1 and rest and len(rest[0].split()) <= 3 and HE.match(rest[0]):
            name, rest = rest[0], rest[1:]  # "יוסי כהן, אינסטלציה כהן, 050..." without an introduction
        biz = re.sub(r"^(?:שם )?העסק(?: שלי)?(?: הוא| נקרא)?\s+|^אני (?:מ|ב)", "", rest[0]).strip() if rest else None
        diag = False if DIAG_OFF.search(text) else True if DIAG_ON.search(text) else None  # the switch of the diagnosis visits, when said
        if not name and diag is None:
            return 0.3, "איך קוראים לך?", {}
        say = lambda v: lab(v[:120] if v else None, "ai_extracted" if v else "original")
        q = "מה מספר הטלפון?" if name and re.search(r"טלפון|נייד|0[0-9]", text) and not phone else None
        return 0.9, None, {"full_name": say(name), "business_name": say(biz), "phone": say(phone), "diagnosis_enabled": diag, "question": q}

    @staticmethod
    def _intent(text):
        """(intent, a question | None). Exactly one kind of request per sentence; a status check is the default."""
        found = {k for k, rx in INTENTS.items() if rx.search(text)}
        if found == {"history", "last_job"} and not re.search(r"היסטוריה|היסטוריית|כל העבודות", text):
            found = {"last_job"}  # "מה עשיתי אצל משה בפעם הקודמת?": "what I did at X" is only the history's phrase when "last time" is absent
        if len(found) > 1:
            return None, "מה לראות: מצב, היסטוריה, סכום לתקופה או העבודה האחרונה?"
        return (found.pop() if found else "status"), None

    def _analyze(self, d):
        events = d["events"]
        found = amounts(" ".join(e["description"] for e in events))
        distinct = sorted({a["value"] for a in found})
        fact = lambda text, source: {"text": text, "source": source}
        out = {
            "extracted": [fact(f"סכום שנכתב בתיעוד: {a['quote']}", "original") for a in found],
            "missing": ([] if d["has_approved_agreement"] else [fact("אין הסכם מאושר", "ai_inference")])
            + ([] if any(e["event_type"] == "initial_diagnosis" for e in events) else [fact("אין אבחון ראשוני בתיעוד", "ai_inference")]),
            "contradictions": [fact("נמצאו בתיעוד סכומים שונים: " + ", ".join(distinct), "ai_inference")] if len(distinct) > 1 else [],
            "additional_work": [fact(e["description"][:200], "ai_extracted") for e in events if e["event_type"] == "new_finding"],
        }
        return (0.9 if events else 0.3), "אין עדיין תיעוד לניתוח. הוסיפו אירוע אחד לפחות", out

    def _check_permission(self, d):
        ch, perms = d["change"], d["permissions"]
        if not perms:
            return 0.9, None, self._perm("outside_scope", None, "אין הרשאה מאושרת לעבודה זו")
        for p in perms:
            if words(ch["description"]) & words(p["scope"]):
                if Decimal(ch["amount"]) <= Decimal(p["remaining"]):
                    return 0.8, None, self._perm("within_scope", p["id"], f"התיאור קרוב להיקף ההרשאה והסכום בתוך היתרה ({p['remaining']})")
                return 0.9, None, self._perm("outside_scope", p["id"], f"הסכום חורג מהיתרה ({p['remaining']})")
        return 0.4, f"האם \"{ch['description'][:80]}\" נכלל בהיקף ההרשאות שאושרו?", self._perm("unclear", None, "לא נמצאה התאמה ברורה להיקף")

    @staticmethod
    def _perm(suggestion, permission_id, reason):
        return {"suggestion": suggestion, "permission_id": permission_id, "disclaimer": DISCLAIMER,
                "reasons": [{"text": reason, "source": "ai_inference"}]}

    def _draft(self, d):
        kind, name, title, notes = d["kind"], d["customer_name"], d["title"], d.get("notes")
        if kind == "completion_summary":
            lines = [f"שלום {name}, העבודה \"{title}\" הושלמה.", f"הסכום המוסכם הסופי: {d['agreed_total']} ₪."]
            lines += [f"שינוי: {c['description']} ({c['amount']} ₪)" for c in d["changes"]]
            lines += [notes] if notes else []
        elif kind == "approval_request":
            lines = [f"שלום {name}, בעבודה \"{title}\" נדרש אישור שלך: {notes or ''}".strip(), "האישור נעשה רק דרך הקישור שיישלח."]
        else:
            lines = [f"שלום {name}, עדכון בנוגע לעבודה \"{title}\": {notes or ''}".strip()]
        text = "\n".join(lines) + "\n(טיוטה מ-mock, לא נשלחה)"
        return (0.9 if notes or kind == "completion_summary" else 0.4), "מה תרצו לומר ללקוח?", {"kind": kind, "text": text, "source": "ai_inference"}

    def _transcribe(self, d):
        return 0.0, "תמלול אמיתי אינו זמין עד שלב 6. הקלידו את התוכן ידנית", {"text": None, "source": "ai_extracted"}
