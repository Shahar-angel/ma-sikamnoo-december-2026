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


def parse_items(toks: list[str]):
    """-> (items, overrun_cap, question). Each kind word (חלק / עבודה / אחר) and "חריגה" starts a segment that ends at the next one or at a full stop;
    the segment's number is its amount. A kind without a number is unknown only when the text says so, otherwise a question."""
    stops = [i for i, t in enumerate(toks) if t in (".", "?", "!", "…")] + [len(toks)]
    anchors = [i for i, t in enumerate(toks) if t in KIND or t == "חריגה"]
    items, cap, ask = [], None, None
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
        add, src, included = vat_flag(toks)
        found = H.amounts(toks)
        known = [a for a in found if a["value"] is not None]
        if included:
            return 0.3, VAT_ASK, {}
        if ask or any(i["amount"] is None for i in items):
            return 0.3, ask or "בתוספת צריך סכום. מה הסכום?", {}
        if not items and (len(known) != 1 or len(found) != 1):
            return 0.3, "מה סכום התוספת לפני מע\"מ?" if not found else "יש כמה סכומים. מה סכום התוספת?", {}
        desc = ", ".join(c for c in clauses(d["text"]) if not H.amounts(H.tokens(c))) or d["text"].strip()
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
        phone = first(PHONE, text) or H.phone_from_speech(H.tokens(text))
        digits = lambda c: any(t in H.DIGIT_WORDS or t.isdigit() for t in H.tokens(c))
        rest = [c for c in parts if not NAME_SAID.search(c) and not digits(c)]
        if not name and len(parts) > 1 and rest and len(rest[0].split()) <= 3 and HE.match(rest[0]):
            name, rest = rest[0], rest[1:]  # "יוסי כהן, אינסטלציה כהן, 050..." without an introduction
        biz = re.sub(r"^(?:שם )?העסק(?: שלי)?(?: הוא| נקרא)?\s+|^אני (?:מ|ב)", "", rest[0]).strip() if rest else None
        if not name:
            return 0.3, "איך קוראים לך?", {}
        say = lambda v: lab(v[:120] if v else None, "ai_extracted" if v else "original")
        q = "מה מספר הטלפון?" if re.search(r"טלפון|נייד|0[0-9]", text) and not phone else None
        return 0.9, None, {"full_name": say(name), "business_name": say(biz), "phone": say(phone), "question": q}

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
