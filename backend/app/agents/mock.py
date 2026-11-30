"""Deterministic stand-in for the real model (stage 6). Every output says "engine": "mock".
It never invents a price: an amount appears only when it is literally in the input text."""
import re
from decimal import Decimal

AMOUNT = re.compile(r"(?:₪\s*(\d[\d,]*(?:\.\d{1,2})?)|(\d[\d,]*(?:\.\d{1,2})?)\s*(?:₪|ש\"ח|ש״ח|שקלים|שקל))")
ADDRESS = re.compile(r"(?:כתובת|ברחוב)[: ]\s*([^\n,.]{3,100})")
CUSTOMER = re.compile(r"לקוח(?:ה)?[: ]\s*([^\n,.]{2,60})")
PHONE = re.compile(r"\b0\d{1,2}-?\d{7}\b")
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
        text = d["text"]
        conf = round(min(0.9, 0.2 + 0.05 * len(text.split())), 2)  # a few words is not enough to propose a job
        return conf, "תארו במשפט או שניים מה הבעיה, באיזו כתובת ומי הלקוח", {
            "title": lab(text.strip().splitlines()[0][:200], "ai_extracted"), "description": lab(text, "original"),
            "address": lab(first(ADDRESS, text), "ai_extracted"), "customer_name": lab(first(CUSTOMER, text), "ai_extracted"),
            "customer_phone": lab(first(PHONE, text), "ai_extracted"), "amounts_mentioned": amounts(text)}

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
