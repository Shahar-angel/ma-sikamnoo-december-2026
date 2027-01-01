"""THE list of what the agent can change. One entry = one thing the professional can also do on a screen, built from the same routes.
class "internal": may be approved by saying "נכון". class "sensitive" (sending to the customer, money, cancelling, deleting, closing a job):
only by a press on the card. The model can only PROPOSE: it never runs a step. A test (tests/test_agent.py) fails when a route that changes data
has no action here and no reason in NOT_HERE."""
import re
from datetime import datetime, time, timedelta
from decimal import Decimal
from urllib.parse import quote

from app.agents import hebrew as H
from app.services.agent.lead import FREE
from app.services.agent.spoken import Said, _number_runs, _weekdays, day_he, phone_ok

KIND_HE = {"diagnosis": "ביקור אבחון", "work": "ביקור עבודה"}
ITEM_HE = {"part": "חלק", "labor": "עבודה", "other": "אחר"}
# field -> (type, label on the card, the one question when it is missing)
FIELDS = {
    "full_name": ("name", "שם", "מה השם?"),
    "business_name": ("name", "שם העסק", "מה שם העסק?"),
    "customer_name": ("name", "לקוח", "מה שם הלקוח?"),
    "customer_phone": ("phone", "טלפון הלקוח", "מה הטלפון של הלקוח?"),
    "phone": ("phone", "טלפון", "מה מספר הטלפון?"),
    "owner_email": ("email", "אימייל", "מה האימייל? אפשר גם להקליד אותו בכרטיס."),
    "email": ("email", "אימייל", "מה האימייל?"),
    "a11y_contact_name": ("name", "איש קשר לנגישות", "מי איש הקשר לנגישות?"),
    "a11y_contact_phone": ("phone", "טלפון לנגישות", "מה הטלפון של איש הקשר לנגישות?"),
    "a11y_contact_email": ("email", "אימייל לנגישות", "מה האימייל לנגישות? הוא חובה. אפשר להגיד באנגלית או להקליד בכרטיס."),
    "vat_mode": ("choice:add,exempt", 'מע"מ', 'עוסק מורשה או עוסק פטור?'),
    "diagnosis_enabled": ("bool", "ביקורי אבחון", "עושים ביקורי אבחון לפני הצעת מחיר?"),
    "notifications": ("bool", "התראות לטלפון", "לשלוח לכם התראה לטלפון כשלקוח עונה, כן או לא?"),
    "address": ("address", "כתובת", "מה הכתובת?"),
    "title": ("text", "העבודה", "מה צריך לעשות?"),
    "description": ("text", "פירוט", "מה לכתוב בפירוט?"),
    "visit_kind": ("choice:diagnosis,work", "סוג הביקור", "זה ביקור אבחון או ביקור עבודה?"),
    "starts_at": ("when", "מועד", "מתי? תאריך ושעה."),
    "delay_minutes": ("int", "איחור בדקות", "בכמה זמן להזיז?"),
    "duration_minutes": ("int", "משך בדקות", "כמה זמן?"),
    "note": ("text", "הערה", "מה ההערה?"),
    "fee": ("money", "עלות הביקור", "כמה עולה הביקור?"),
    "add_vat": ("bool", 'להוסיף מע"מ', 'להוסיף מע"מ?'),
    "items": ("items", "פריטים", "מה הפריטים ומה המחירים?"),
    "overrun_cap": ("money", "חריגה מוסכמת", "עד איזה סכום?"),
    "text": ("text", "מה נכתב", "מה לכתוב?"),
    "show_customer": ("bool", "להציג ללקוח", "להציג את זה ללקוח?"),
    "summary": ("text", "סיכום", "מה עשיתם בעבודה?"),
    "maximum_amount": ("money", "עד סכום", "עד איזה סכום לבקש רשות?"),
    "scope": ("text", "על מה הרשות", "על מה מבקשים רשות?"),
    "day_before": ("bool", "תזכורת יום לפני", "להזכיר יום לפני?"),
    "hours_before": ("int", "תזכורת שעות לפני", "כמה שעות לפני להזכיר? אפס מבטל."),
    "force": ("bool", "לקוח נוסף עם אותו טלפון", "לפתוח לקוח חדש בכל זאת?"),
    "clear": ("clear", "למחוק", "מה למחוק?"),
}
# optional profile fields that can be emptied, and the word that names each
CLEARABLE = {"business_name": "עסק", "phone": "טלפון", "owner_email": "מייל", "website": "אתר"}
REMOVE = re.compile(r"תמחק|מחק|למחוק|תוריד|להוריד|תסיר|להסיר|הסר|בלי|אין לי|תרוקן")
MONEY_FIELDS = ("fee", "overrun_cap", "maximum_amount", "items")


class Plan:
    """What an open item means right now: the card, what is missing, and the calls that carry it out."""

    def __init__(self, title: str, steps=(), missing=(), page: str | None = None, after: dict | None = None, sensitive: bool = False,
                 button: str = "נכון", extra=(), resume: bool = False):
        self.resume = resume  # the steps build one thing: after a failure, a retry goes on from the step that failed
        self.title, self.steps, self.page, self.after, self.sensitive, self.button = title, list(steps), page, after, sensitive, button
        self.missing = list(missing)  # [(field, question)]
        self.extra = list(extra)  # [(label, value, is_money)] shown on the card after the fields


class Action:
    def __init__(self, name, cls, description, targets, fields, required, plan):
        self.name, self.cls, self.description, self.targets, self.fields, self.required, self.plan = name, cls, description, targets, fields, required, plan


ACTIONS: dict[str, Action] = {}


def action(name, cls, description, targets=(), fields=(), required=()):
    def wrap(fn):
        ACTIONS[name] = Action(name, cls, description, tuple(targets), tuple(fields), tuple(required), fn)
        return fn
    return wrap


EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")


def house_digits(address: str) -> str:
    """"הבנים שמונה" -> "הבנים 8". A number inside a street's name stays: "ששת הימים", "אחד העם"."""
    found = list(H.TOK.finditer(address))
    toks = [m[0] for m in found]
    for a, b, v in reversed(_number_runs(toks)):
        if a and toks[a][-1] != "ת" and toks[a] not in ("שני", "שתי") and not (b < len(toks) and toks[b].startswith("ה")):
            address = address[:found[a].start()] + str(v) + address[found[b - 1].end():]
    return address


def clean(new: dict, said: Said, old: dict) -> tuple[dict, list[tuple[str, str]]]:
    """The model's fields -> only what was really said or was already there, and the questions about what was refused (or only partly kept).
    A "when" value is the pair {"date", "time"}."""
    out, asks = {}, []
    for k, v in new.items():
        if k not in FIELDS or v is None or v == "" or v == []:
            continue
        kind, _, ask = FIELDS[k]
        if v == old.get(k):
            continue
        given = v
        if k.startswith("a11y_contact_") and v in said.own:  # "אני": the professional's own saved details
            pass
        elif kind == "name":
            v = said.name(str(v)[:120].strip())
        elif kind == "phone":
            v = said.phone(str(v))
        elif kind == "email":
            v = said.email(str(v).strip()[:254])
            if v and not EMAIL.fullmatch(v):  # Hebrew and English mixed: it could never be saved, so it never reaches a card
                said.unwritten = "את האימייל לא הצלחתי לכתוב, אפשר להקליד אותו. ממשיכים בלעדיו"
                continue
        elif kind == "money":
            if k == "fee" and FREE.search(said.turns[-1] if said.turns else ""):
                continue  # "בלי תשלום" is a visit with no price, never a question about the price
            v = said.amount(v)
            v = None if v is not None and Decimal(str(v)) == 0 else v
        elif k == "hours_before" and said.number(v, hours=True) is None and not any("שע" in t for t in said.turns):
            continue  # hours nobody spoke of are no hours, never a question about them
        elif kind == "int":
            v = said.number(v, hours=k == "hours_before")
        elif kind == "bool":
            v = v if isinstance(v, bool) else None
        elif kind == "clear":  # only what the latest words ask to remove, by name
            heard = said.turns[-1] if said.turns else ""
            v = [x for x in v if x in CLEARABLE and CLEARABLE[x] in heard and REMOVE.search(heard)] or None
        elif kind.startswith("choice:"):
            v = v if v in kind[7:].split(",") else None
        elif kind == "when":
            given = v.get("date")
            v, q = said.when(v.get("date"), v.get("time"))
            if q:
                asks.append((k, q))
            elif v == old.get(k):
                continue
        elif kind == "address":
            given = str(v).strip()[:300]
            v, cut = said.address(given)
            v = v and house_digits(v)
            if cut and said.tried.get(k) == given:
                v = given
            elif cut:
                said.refused[k] = given
                asks.append((k, "מה מספר הבית?"))
        elif kind == "items":
            rows = []
            for i in v[:50] if isinstance(v, list) else []:
                d = str((i or {}).get("description") or "").strip()[:200]
                if not d:
                    continue
                prior = next((o for o in old.get("items", []) if o["description"] == d), None)
                amt = i.get("amount")
                amt = said.amount(amt) or (prior or {}).get("amount") if amt not in (None, "") else (prior or {}).get("amount")
                latest = said.turns[-1] if said.turns else ""
                if amt is not None and (Decimal(str(amt)) == 0 or re.search("כל אחד|כל אחת", latest)):
                    amt = None  # zero, or a price per piece: the total is asked, never calculated by the model
                rows.append({"kind": i.get("kind") if i.get("kind") in ITEM_HE else "other", "description": d, "amount": amt})
            v = rows or None
        else:
            v = str(v).strip()[:2000]
        limit = {"name": 120, "address": 300}.get(kind)
        if v is None and limit and said.tried.get(k) == str(given).strip()[:limit]:
            v = str(given).strip()[:limit]  # the same again after one refusal: it goes on the card, which is approved anyway
        if v is None:
            if given:
                said.refused[k] = str(given).strip()[:300]
            if not any(f == k for f, _ in asks):
                asks.append((k, ask))
        else:
            out[k] = v
    return out, asks


def card_value(k: str, v) -> str:
    kind = FIELDS[k][0]
    if kind == "bool":
        return "כן" if v else "לא"
    if k == "vat_mode":
        return 'עוסק מורשה (מוסיפים מע"מ)' if v == "add" else "עוסק פטור"
    if k == "visit_kind":
        return KIND_HE[v]
    if k == "clear":
        return ", ".join(FIELDS[x][1] if x in FIELDS else "אתר האינטרנט" for x in v)
    if kind == "when":
        at = H.to_local(datetime.fromisoformat(v))
        return f"{day_he(at.date())} ב-{at:%H:%M}"
    if kind == "money":
        return f"₪{v.removesuffix('.00')}"
    if kind == "items":
        return "; ".join(f"{ITEM_HE[i['kind']]}: {i['description']} {'₪' + i['amount'].removesuffix('.00') if i['amount'] else '(בלי מחיר)'}" for i in v)
    return str(v)


def _need(f: dict, keys) -> list[tuple[str, str]]:
    return [(k, FIELDS[k][2]) for k in keys if f.get(k) in (None, "", [])]


def _bad_phone(f: dict, keys) -> list[tuple[str, str]]:
    return [(k, "הטלפון לא נשמע שלם. אפשר להגיד אותו שוב?") for k in keys if f.get(k) and not phone_ok(f[k])]


def _u(page: str, **ids) -> str:
    q = "&".join(f"{k}={quote(str(v))}" for k, v in ids.items() if v)
    return f"/pages/{page}.html" + (f"?{q}" if q else "")


def _not_found(title: str, field: str, question: str = "אצל איזה לקוח?") -> Plan:
    """The title says what was wanted; one simple question says what is needed."""
    return Plan(title, missing=[(field, question)])


def _none_there(title: str, found, lack: str) -> Plan:
    """A job was found but not the thing in it: say so, then ask whose was meant."""
    return _not_found(title, "work_order_id", f"{lack} אצל איזה לקוח התכוונתם?" if found else "אצל איזה לקוח?")


# ---- shared reads ----
async def job(c, f) -> tuple[dict | None, dict | None]:
    """(work order, customer) of f["work_order_id"], through the user's own routes."""
    wo = await c.api.maybe(f"/work-orders/{f['work_order_id']}") if f.get("work_order_id") else None
    return wo, (await c.api.maybe(f"/customers/{wo['customer_id']}") if wo else None)


async def appointment(c, f):
    wo, cust = await job(c, f)
    if not wo:
        return wo, cust, None
    appts = (await c.api.get(f"/work-orders/{wo['id']}/appointments?limit=100"))["items"]
    live = [a for a in appts if a["status"] not in ("cancelled", "declined")]
    if f.get("appointment_id"):
        a = next((x for x in live if x["id"] == f["appointment_id"]), None)
    else:  # the nearest one ahead, else the latest
        ahead = sorted((x for x in live if datetime.fromisoformat(x["starts_at"]) > c.now), key=lambda x: x["starts_at"])
        a = ahead[0] if ahead else (max(live, key=lambda x: x["starts_at"]) if live else None)
    return wo, cust, a


async def records(c, wo_id: str, table: str) -> list[dict]:
    return (await c.api.get(f"/work-orders/{wo_id}/{table}?limit=100"))["items"]


# ---- profile ----
PROFILE_KEYS = ("full_name", "business_name", "phone", "owner_email", "vat_mode", "diagnosis_enabled", "notifications", "a11y_contact_name", "a11y_contact_phone", "a11y_contact_email")


@action("set_profile", "internal", "Fill or change the professional's own profile and settings, including the one choice about phone notifications.", fields=(*PROFILE_KEYS, "clear"))
async def _profile(c, f):
    p = c.profile or {}
    body = {**{k: p.get(k) for k in (*PROFILE_KEYS, "website") if p.get(k) is not None}, **{k: f[k] for k in PROFILE_KEYS if k in f}}
    for a11y, own in (("a11y_contact_name", "full_name"), ("a11y_contact_phone", "phone"), ("a11y_contact_email", "owner_email")):
        if not p and not body.get(a11y) and body.get(own):  # only on the first fill: a change of one field never touches another  # as the form does: the owner is the contact unless another is named
            body[a11y] = body[own]
    for k in f.get("clear", ()):
        body[k] = None  # a sent null empties it
    missing = _need(body, ("full_name",) if p else ("full_name", "phone", "a11y_contact_email", "notifications"))
    missing += _bad_phone(f, ("phone", "a11y_contact_phone"))
    if p and not f:
        missing.append(("full_name", "מה לשנות בפרופיל?"))
    return Plan("הפרופיל שלכם" if not p else "שינוי בפרופיל", [("PUT", "/profile", body)], missing, _u("profile"), sensitive=bool(f.get("clear")),
                button="אישור המחיקה" if f.get("clear") else "נכון")


# ---- customers ----
@action("create_customer", "internal", "Add a new customer.", fields=("full_name", "phone", "address", "email", "force"), required=("full_name", "phone"))
async def _create_customer(c, f):
    missing = _need(f, ("full_name", "phone")) + _bad_phone(f, ("phone",))
    if not missing and not f.get("force"):
        same = (await c.api.get(f"/customers?q={quote(f['phone'])}&limit=5"))["items"]
        if same:
            missing.append(("force", f"כבר יש לקוח עם הטלפון הזה: {same[0]['full_name']}. לפתוח לקוח חדש בכל זאת?"))
    body = {k: f.get(k) for k in ("full_name", "phone", "address", "email") if f.get(k)}
    return Plan(f"לקוח חדש: {f.get('full_name', '')}".rstrip(": "), [("POST", "/customers", body)], missing, _u("customers"))


@action("update_customer", "internal", "Change an existing customer's name, phone, address or e-mail.", targets=("customer_id",), fields=("full_name", "phone", "address", "email"))
async def _update_customer(c, f):
    cust = await c.api.maybe(f"/customers/{f['customer_id']}") if f.get("customer_id") else None
    if not cust:
        return _not_found("שינוי פרטי לקוח", "customer_id", "של איזה לקוח?")
    body = {k: f[k] for k in ("full_name", "phone", "address", "email") if f.get(k)}
    missing = _bad_phone(f, ("phone",)) + ([] if body else [("phone", "מה לעדכן אצל הלקוח?")])
    return Plan(f"עדכון פרטים של {cust['full_name']}", [("PATCH", f"/customers/{f['customer_id']}", body)], missing, _u("customer", id=f["customer_id"]))


# ---- jobs ----
@action("open_job", "internal", "Open a new job for an existing customer (customer_id) or a new one (customer_name, customer_phone, address). May set the first visit. Prices are optional (they need a press).",
        targets=("customer_id",), fields=("customer_name", "customer_phone", "address", "title", "description", "visit_kind", "starts_at", "items", "add_vat", "fee"), required=("title",))
async def _open_job(c, f):
    cust = await c.api.maybe(f"/customers/{f['customer_id']}") if f.get("customer_id") else None
    missing = [] if cust else _need(f, ("customer_name", "customer_phone", *(("address",) if f.get("starts_at") or f.get("visit_kind") else ()))) + _bad_phone(f, ("customer_phone",))
    missing += _need(f, ("title",))
    if f.get("visit_kind") and not f.get("starts_at"):
        missing += _need(f, ("starts_at",))
    if f.get("items") and any(i["amount"] is None for i in f["items"]):
        missing.append(("items", "חסר מחיר לאחד הפריטים. כמה הוא עולה?"))
    steps = [] if cust else [("POST", "/customers", {"full_name": f.get("customer_name"), "phone": f.get("customer_phone"), "address": f.get("address") or ""})]
    cid = (lambda r: cust["id"]) if cust else (lambda r: r[0]["id"])
    n = len(steps)  # the index of the work order among the results
    steps.append(lambda r: ("POST", "/work-orders", {"customer_id": cid(r), "title": f.get("title"), **{k: f[k] for k in ("description", "address") if f.get(k)}}))
    steps.append(lambda r: ("PATCH", f"/work-orders/{r[n]['id']}", {"status": "open"}))
    if f.get("starts_at"):
        kind = f.get("visit_kind") or ("diagnosis" if (c.profile or {}).get("diagnosis_enabled") is not False and not f.get("items") else "work")
        fee = {"net_amount": f["fee"], "add_vat": bool(f.get("add_vat"))} if f.get("fee") and kind == "diagnosis" else {}
        steps.append(lambda r: ("POST", f"/work-orders/{r[n]['id']}/appointments", {"kind": kind, "starts_at": f["starts_at"], **fee}))
    if f.get("items"):
        add = f.get("add_vat", (c.profile or {}).get("vat_mode") != "exempt")
        steps.append(lambda r: ("POST", f"/work-orders/{r[n]['id']}/agreements", {"items": f["items"], "add_vat": add, "is_estimate": True, "terms": "הצעת מחיר"}))
    name = cust["full_name"] if cust else f.get("customer_name", "")
    return Plan(f"עבודה חדשה{' אצל ' + name if name else ''}", steps, missing, _u("job"), sensitive=bool(f.get("items") or f.get("fee")), resume=True)


@action("update_job", "internal", "Change a job's title, description or address. Only when asked to change one of them.", targets=("work_order_id",), fields=("title", "description", "address"))
async def _update_job(c, f):
    wo, cust = await job(c, f)
    if not wo:
        return _not_found("שינוי בעבודה", "work_order_id")
    body = {k: f[k] for k in ("title", "description", "address") if f.get(k)}
    return Plan(f"עדכון העבודה של {cust['full_name']}", [("PATCH", f"/work-orders/{wo['id']}", body)], [] if body else [("title", "מה לעדכן בעבודה?")], _u("job", id=wo["id"]))


@action("start_work", "internal", "Mark the work as in progress. Nothing is sent to the customer.", targets=("work_order_id",))
async def _start_work(c, f):
    wo, cust = await job(c, f)
    if not wo:
        return _not_found("התחלת עבודה", "work_order_id")
    return Plan(f"התחלת העבודה אצל {cust['full_name']}", [("PATCH", f"/work-orders/{wo['id']}", {"status": "in_progress"})], page=_u("job", id=wo["id"]))


@action("close_job", "sensitive", "Close a finished job.", targets=("work_order_id",))
async def _close_job(c, f):
    wo, cust = await job(c, f)
    if not wo:
        return _not_found("סגירת עבודה", "work_order_id")
    missing = [] if wo["status"] == "completed" else [("work_order_id", "אפשר לסגור רק עבודה שהסתיימה.")]
    return Plan(f"סגירת העבודה של {cust['full_name']}: {wo['title']}", [("PATCH", f"/work-orders/{wo['id']}", {"status": "closed"})], missing, _u("job", id=wo["id"]), sensitive=True, button="סגירת העבודה")


@action("finish_job", "sensitive", "Finish the work: mark it completed and keep the summary of what was done. The final bill is then offered to the customer.",
        targets=("work_order_id",), fields=("summary",), required=("summary",))
async def _finish_job(c, f):
    wo, cust = await job(c, f)
    if not wo:
        return _not_found("סיום עבודה", "work_order_id")
    missing = _need(f, ("summary",))
    steps = [] if wo["status"] == "completed" else [("POST", f"/work-orders/{wo['id']}/complete", None)]
    steps.append(("POST", f"/work-orders/{wo['id']}/completion-summary", {"text": f.get("summary")}))
    return Plan(f"סיום העבודה אצל {cust['full_name']}", steps, missing, _u("job", id=wo["id"]), {"message": "completion", "work_order_id": wo["id"]}, True, "סיום העבודה")


# ---- visits ----
async def warnings(c, at: str | None, skip: str | None = None, job: str | None = None) -> list[tuple]:
    """What the professional should notice before approving a visit time. Nothing is blocked."""
    if not at:
        return []
    when = datetime.fromisoformat(at)
    local = H.to_local(when)
    out = []
    lo, hi = (quote((when + timedelta(hours=n)).isoformat()) for n in (-1, 1))
    for x in (await c.api.get(f"/appointments?from={lo}&to={hi}&limit=10"))["items"]:
        other = datetime.fromisoformat(x["starts_at"])
        if x["id"] != skip and x["status"] not in ("cancelled", "declined") and abs(other - when) < timedelta(hours=1):
            out.append(f"בשעה הזו כבר יש ביקור אצל {x['customer_name']} ב-{H.to_local(other):%H:%M}")
            break
    if local.weekday() == 5 or local.weekday() == 4 and local.hour >= 15:
        out.append("המועד בשבת או בכניסתה")
    if not 7 <= local.hour < 21:
        out.append(f"השעה {local:%H:%M} היא מחוץ לשעות הרגילות")
    if job and not skip:  # a new visit on a job that has one coming: shown, so that a move is not booked twice
        coming = [x for x in await records(c, job, "appointments") if x["status"] not in ("cancelled", "declined") and datetime.fromisoformat(x["starts_at"]) > c.now]
        if coming:
            out.append(f"בעבודה הזו כבר יש ביקור ב{card_value('starts_at', coming[0]['starts_at'])}. אם התכוונתם להזיז אותו, אמרו \"להזיז\"")
    said = _weekdays(c.said.tokens[-1] if c.said.tokens else [], set())[0]
    if said and local.weekday() not in said:
        out.append(f"נאמר יום אחר בשבוע: התאריך הוא {day_he(local.date())}")
    return [("שימו לב", w, False) for w in out]


@action("schedule_visit", "internal", "Set a diagnosis visit or a work visit for a job.", targets=("work_order_id",),
        fields=("visit_kind", "starts_at", "duration_minutes", "note", "fee", "add_vat"), required=("starts_at",))
async def _schedule(c, f):
    wo, cust = await job(c, f)
    if not wo:
        return _not_found("קביעת ביקור", "work_order_id")
    kind = f.get("visit_kind") or ("diagnosis" if (c.profile or {}).get("diagnosis_enabled") is not False and wo["status"] == "open" and not await records(c, wo["id"], "agreements") else "work")
    body = {"kind": kind, "starts_at": f.get("starts_at"), **{k: f[k] for k in ("duration_minutes", "note") if f.get(k)},
            **({"net_amount": f["fee"], "add_vat": bool(f.get("add_vat"))} if f.get("fee") and kind == "diagnosis" else {})}
    return Plan(f"{KIND_HE[kind]} אצל {cust['full_name']}", [("POST", f"/work-orders/{wo['id']}/appointments", body)], _need(f, ("starts_at",)),
                _u("job", id=wo["id"]), sensitive="net_amount" in body, extra=await warnings(c, f.get("starts_at"), job=wo["id"]))


@action("move_visit", "sensitive", "Move an existing visit to another time, or by some minutes when running late. The customer is told.",
        targets=("work_order_id", "appointment_id"), fields=("starts_at", "delay_minutes"))
async def _move_visit(c, f):
    wo, cust, a = await appointment(c, f)
    if not a:
        return _none_there("שינוי מועד ביקור", wo, "אין ביקור קרוב בעבודה הזו.")
    at = f.get("starts_at")
    if not at and f.get("delay_minutes"):
        at = (datetime.fromisoformat(a["starts_at"]) + timedelta(minutes=f["delay_minutes"])).isoformat()
    body = {"version": a["version"], "starts_at": at}
    extra = [("מועד חדש", card_value("starts_at", at), False)] if at and not f.get("starts_at") else []
    if at:
        extra += [("המועד עד עכשיו", card_value("starts_at", a["starts_at"]), False), *await warnings(c, at, a["id"])]
    return Plan(f"שינוי מועד אצל {cust['full_name']}", [("POST", f"/appointments/{a['id']}/reschedule", body)], [] if at else _need(f, ("starts_at",)),
                _u("job", id=wo["id"]), {"message": "reschedule", "work_order_id": wo["id"], "old": a["starts_at"]}, True, "שינוי המועד", extra)


@action("cancel_visit", "sensitive", "Cancel a visit.", targets=("work_order_id", "appointment_id"))
async def _cancel_visit(c, f):
    wo, cust, a = await appointment(c, f)
    if not a:
        return _none_there("ביטול ביקור", wo, "אין ביקור קרוב בעבודה הזו.")
    return Plan(f"ביטול {KIND_HE[a['kind']]} אצל {cust['full_name']}", [("POST", f"/appointments/{a['id']}/cancel", {"version": a["version"]})], page=_u("job", id=wo["id"]),
                sensitive=True, button="ביטול הביקור", extra=[("מועד", card_value("starts_at", a["starts_at"]), False)])


@action("send_visit", "sensitive", "Send the customer a WhatsApp link to approve a visit.", targets=("work_order_id", "appointment_id"))
async def _send_visit(c, f):
    wo, cust, a = await appointment(c, f)
    if not a:
        return _none_there("שליחת ביקור לאישור", wo, "אין ביקור קרוב בעבודה הזו.")
    return Plan(f"שליחת הביקור לאישור של {cust['full_name']}", page=_u("job", id=wo["id"]), after={"message": "visit", "work_order_id": wo["id"], "appointment_id": a["id"]},
                sensitive=True, button="פתיחת וואטסאפ", extra=[("מועד", card_value("starts_at", a["starts_at"]), False)])


def day_before_at(starts_at: str) -> datetime:
    """When the sender would send the day-before reminder: the same rule as reminder_shift in the database (no night messages)."""
    t = H.to_local(datetime.fromisoformat(starts_at))
    day, at = t.date() - timedelta(days=1), t.time()
    if at.hour >= 21:
        at = time(20)
    elif at.hour < 7:
        day, at = day - timedelta(days=1), time(20)
    return H.from_local(datetime.combine(day, at))


@action("set_reminders", "sensitive", "Choose the reminders of a visit (they are messages to the customer).", targets=("work_order_id", "appointment_id"),
        fields=("day_before", "hours_before"))
async def _reminders(c, f):
    wo, cust, a = await appointment(c, f)
    if not a:
        return _none_there("תזכורות לביקור", wo, "אין ביקור קרוב בעבודה הזו.")
    cur = (await c.api.get(f"/appointments/{a['id']}/reminders?limit=1"))["prefs"]
    hours = f.get("hours_before") if "day_before" in f or "hours_before" in f else cur["hours_before"]  # nobody asked for hours: none are saved
    if not (f.get("day_before") or hours or cur["day_before"] or cur["hours_before"]) and ("day_before" in f or "hours_before" in f):  # M13
        return _not_found("תזכורות לביקור", "work_order_id", "אין תזכורות לביקור הזה, אז לא שיניתי כלום.")
    body = {"day_before": f.get("day_before", cur["day_before"]), "hours_before": hours or None}
    missing = [] if "day_before" in f or "hours_before" in f else [("day_before", FIELDS["day_before"][2])]
    if f.get("day_before") and day_before_at(a["starts_at"]) <= c.now:
        missing.append(("hours_before", "כבר מאוחר לתזכורת של יום לפני. אפשר כמה שעות לפני, כמה?"))
    # whatever is saved is on the card, also what nobody said
    also = [] if "day_before" in f or not body["day_before"] else [("תזכורת יום לפני", "כן, כמו עכשיו", False)]
    if "hours_before" not in f and cur["hours_before"] and not body["hours_before"]:
        also.append(("תזכורת שעות לפני", f"{cur['hours_before']} שעות, תבוטל", False))
    return Plan(f"תזכורות לביקור אצל {cust['full_name']}", [("PUT", f"/appointments/{a['id']}/reminders", body)], missing, _u("job", id=wo["id"]), sensitive=True, button="שמירת התזכורות", extra=[("מועד הביקור", card_value("starts_at", a["starts_at"]), False), *also])


# ---- what happened, the estimate, additions, permissions ----
@action("record_note", "internal", "Use when asked to write down or add a note about something seen or done on an existing job (not update_job or open_job). Internal unless the professional asks to show the customer.",
        targets=("work_order_id",), fields=("text", "show_customer"), required=("text",))
async def _note(c, f):
    wo, cust = await job(c, f)
    if not wo:
        return _not_found("הערה בתיק", "work_order_id")
    show = bool(f.get("show_customer"))
    body = {"description": f.get("text"), "source_type": "original", **({"event_type": "work_progress"} if show else {"event_type": "system", "visibility": "internal"})}
    seen = [a for a in await records(c, wo["id"], "appointments") if a["kind"] == "diagnosis" and a["status"] == "confirmed" and datetime.fromisoformat(a["starts_at"]) <= c.now]
    if seen:
        last = max(seen, key=lambda a: a["starts_at"])["id"]
        if not any(e.get("source_reference") == f"visit_note:{last}" for e in await records(c, wo["id"], "events")):
            body["source_reference"] = f"visit_note:{last}"
    return Plan(f"הערה בתיק של {cust['full_name']}", [("POST", f"/work-orders/{wo['id']}/events", body)], _need(f, ("text",)), _u("job", id=wo["id"]), sensitive=show)


def _priced(f, need_amounts: bool) -> list[tuple[str, str]]:
    missing = _need(f, ("items",))
    if need_amounts and any(i["amount"] is None for i in f.get("items", [])):
        missing.append(("items", "חסר מחיר לאחד הפריטים. כמה הוא עולה?"))
    return missing


@action("draft_estimate", "sensitive", "Prepare or replace the price estimate of a job (items and VAT). Saved as a draft, not sent.",
        targets=("work_order_id",), fields=("items", "add_vat", "overrun_cap"), required=("items",))
async def _draft(c, f):
    wo, cust = await job(c, f)
    if not wo:
        return _not_found("הצעת מחיר", "work_order_id")
    body = {"items": f.get("items"), "add_vat": f.get("add_vat", (c.profile or {}).get("vat_mode") != "exempt"), "is_estimate": True,
            **({"overrun_cap": f["overrun_cap"]} if f.get("overrun_cap") else {}), "terms": "הצעת מחיר"}
    # a price on every line before there is a button, unless they say to leave it out
    return Plan(f"הצעת מחיר ל{cust['full_name']}", [("POST", f"/work-orders/{wo['id']}/agreements", body)], _priced(f, not any("בלי מחיר" in t for t in c.said.turns)), _u("job", id=wo["id"]), sensitive=True, button="שמירת הטיוטה")


async def _latest(c, wo_id, table, statuses, record_id=None):
    rows = [r for r in await records(c, wo_id, table) if r["status"] in statuses and record_id in (None, r["id"])]
    return max(rows, key=lambda r: r["created_at"]) if rows else None


@action("send_estimate", "sensitive", "Send the ready estimate to the customer for approval. To fix it and send again in one step pass all its lines with the new amounts.",
        targets=("work_order_id",), fields=("items", "add_vat"))
async def _send_estimate(c, f):
    wo, cust = await job(c, f)
    if not wo:
        return _not_found("שליחת הצעת מחיר", "work_order_id")
    a = await _latest(c, wo["id"], "agreements", ("draft", "rejected", "pending"))
    if not a and f.get("items"):  # a price still on a card: written and sent in one press
        body = {"items": f["items"], "add_vat": f.get("add_vat", (c.profile or {}).get("vat_mode") != "exempt"), "is_estimate": True, "terms": "הצעת מחיר"}
        return Plan(f"שליחת הצעת המחיר ל{cust['full_name']}", [("POST", f"/work-orders/{wo['id']}/agreements", body), lambda r: ("POST", f"/agreements/{r[0]['id']}/submit", {"version": r[0]["version"]})],
                    _priced(f, True), _u("job", id=wo["id"]), {"message": "estimate", "work_order_id": wo["id"]}, True, "אישור ושליחה", resume=True)
    if not a:
        return Plan(f"שליחת הצעה ל{cust['full_name']}", missing=[("items", "עוד אין הצעת מחיר. מה הפריטים והמחירים?")], sensitive=True)
    steps = []
    if f.get("items"):  # fixed and sent again: one card, one press
        body = {"items": f["items"], "add_vat": f.get("add_vat", a["add_vat"]), "is_estimate": True, "terms": "הצעת מחיר", **({"overrun_cap": a["overrun_cap"]} if a.get("overrun_cap") else {})}
        steps = [("POST", f"/work-orders/{wo['id']}/agreements", body), lambda r: ("POST", f"/agreements/{r[0]['id']}/submit", {"version": r[0]["version"]})]
        return Plan(f"שליחת הצעת המחיר המתוקנת ל{cust['full_name']}", steps, _priced(f, True), _u("job", id=wo["id"]), {"message": "estimate", "work_order_id": wo["id"]},
                    True, "אישור ושליחה", [("ההצעה הקודמת", f"₪{a['total_amount']}", True)], resume=True)
    if a["status"] == "rejected":
        body = {"items": a["items"], "add_vat": a["add_vat"], "is_estimate": True, "terms": "הצעת מחיר", **({"overrun_cap": a["overrun_cap"]} if a.get("overrun_cap") else {})}
        steps = [("POST", f"/work-orders/{wo['id']}/agreements", body), lambda r: ("POST", f"/agreements/{r[0]['id']}/submit", {"version": r[0]["version"]})]
    elif a["status"] == "draft":
        steps = [("POST", f"/agreements/{a['id']}/submit", {"version": a["version"]})]
    return Plan(f"שליחת הצעת המחיר ל{cust['full_name']}", steps, page=_u("job", id=wo["id"]), after={"message": "estimate", "work_order_id": wo["id"]},
                sensitive=True, button="אישור ושליחה", extra=[("סך הכול", f"₪{a['total_amount']}", True)])


@action("withdraw_estimate", "sensitive", "Take back an estimate that is waiting for the customer.", targets=("work_order_id",))
async def _withdraw(c, f):
    wo, cust = await job(c, f)
    a = wo and await _latest(c, wo["id"], "agreements", ("pending",))
    if not a:
        return _none_there("ביטול הצעת מחיר", wo, "אין הצעה שמחכה ללקוח.")
    return Plan(f"ביטול ההצעה אצל {cust['full_name']}", [("POST", f"/agreements/{a['id']}/withdraw", None)], page=_u("job", id=wo["id"]), sensitive=True, button="ביטול ההצעה", extra=[("סך הכול", f"₪{a['total_amount']}", True)])


@action("add_change", "sensitive", "An addition or extra cost on a job. It is sent to the customer for approval.", targets=("work_order_id",),
        fields=("description", "items", "add_vat"), required=("items",))
async def _add_change(c, f):
    wo, cust = await job(c, f)
    if not wo:
        return _not_found("תוספת לעבודה", "work_order_id")
    items = f.get("items") or []
    body = {"description": f.get("description") or ", ".join(i["description"] for i in items), "items": items,
            "add_vat": f.get("add_vat", (c.profile or {}).get("vat_mode") != "exempt")}
    steps = [("POST", f"/work-orders/{wo['id']}/changes", body), lambda r: ("POST", f"/changes/{r[0]['id']}/submit", {"version": r[0]["version"]})]
    return Plan(f"תוספת לעבודה של {cust['full_name']}", steps, _priced(f, True), _u("job", id=wo["id"]), {"message": "change", "work_order_id": wo["id"]}, True, "אישור ושליחה", resume=True)


@action("update_change", "sensitive", "Change an addition that was sent and not answered yet (or saved and not sent): its lines, amounts or description. It is sent again for approval.",
        targets=("work_order_id", "record_id"), fields=("description", "items", "add_vat"))
async def _update_change(c, f):
    wo, cust = await job(c, f)
    live = [r for r in await records(c, wo["id"], "changes") if r["status"] in ("draft", "pending") and f.get("record_id") in (None, r["id"])] if wo else []
    if len(live) != 1:
        return _none_there("עדכון תוספת", wo, "יש כמה תוספות פתוחות, בחרו אחת במסך העבודה," if live else "אין תוספת פתוחה.")
    ch = live[0]
    old = ch.get("items") or []
    was = {i["description"]: i.get("amount") for i in old}
    items = [{**i, "amount": i["amount"] if i.get("amount") is not None else was.get(i["description"])} for i in f.get("items") or old]
    auto = lambda rows: ", ".join(i["description"] for i in rows)
    body = {"description": f.get("description") or (auto(items) if items and ch["description"] == auto(old) else ch["description"]),
            **({"items": items, "add_vat": f.get("add_vat", ch.get("add_vat"))} if items else {})}
    missing = _priced({"items": items}, True) if f.get("items") else []
    same = lambda rows: [(i["description"], Decimal(str(i.get("amount") or 0))) for i in rows]
    if ch["status"] != "draft" and not missing and body["description"] == ch["description"] and same(items) == same(old) and body.get("add_vat", ch.get("add_vat")) == ch.get("add_vat"):
        missing = [("items", "מה לשנות בתוספת? אמרו את הסכום החדש.")]  # also an amount that was not understood: never resend the old one as new
    steps = [("PATCH", f"/changes/{ch['id']}", body), lambda r: ("POST", f"/changes/{ch['id']}/submit", {"version": r[0]["version"]})]
    return Plan(f"עדכון התוספת של {cust['full_name']}", steps, missing, _u("job", id=wo["id"]), {"message": "change", "work_order_id": wo["id"]}, True, "אישור ושליחה",
                [("התוספת עד עכשיו", f"₪{ch['additional_amount']}", True)], resume=True)


@action("stop_links", "sensitive", "Cancel the links that were sent to this job's customer, when asked to (wrong number, sent to the wrong person). They stop working.", targets=("work_order_id",))
async def _stop_links(c, f):
    wo, cust = await job(c, f)
    if not wo:
        return _not_found("ביטול הקישור", "work_order_id")
    return Plan(f"ביטול הקישורים של {cust['full_name']}", [("DELETE", f"/work-orders/{wo['id']}/portal-link", None)], page=_u("job", id=wo["id"]), sensitive=True,
                button="ביטול הקישורים ללקוח", extra=[("שימו לב", "הקישורים שנשלחו יפסיקו לעבוד, וגם העותק באפליקציה של הלקוח. כדי שהלקוח יראה שוב, שולחים קישור חדש", False)])


@action("send_again", "sensitive", "Send the customer again, in one WhatsApp message, everything that waits for their answer (visit, estimate, addition, permission).", targets=("work_order_id",))
async def _send_again(c, f):
    wo, cust = await job(c, f)
    req = wo and await c.api.get(f"/work-orders/{wo['id']}/request")
    if not req or not req["parts"]:
        return _none_there("שליחה שוב", wo, "אין משהו שמחכה לתשובת הלקוח.")
    if req["expired"]:
        return _none_there("שליחה שוב", wo, "המועד שנשלח כבר עבר, צריך לקבוע מועד חדש.")
    what = {"appointment": "מועד", "agreement": "הצעת מחיר", "change_request": "תוספת", "permission": "בקשת אישור"}
    return Plan(f"שליחה שוב ל{cust['full_name']}", page=_u("job", id=wo["id"]), after={"message": "again", "work_order_id": wo["id"]},
                sensitive=True, button="פתיחת וואטסאפ", extra=[("מחכה לתשובה", ", ".join(what[p["type"]] for p in req["parts"]), False)])


@action("cancel_change", "sensitive", "Cancel an addition that the customer has not answered.", targets=("work_order_id", "record_id"))
async def _cancel_change(c, f):
    wo, cust = await job(c, f)
    ch = wo and await _latest(c, wo["id"], "changes", ("draft", "pending"), f.get("record_id"))
    if not ch:
        return _none_there("ביטול תוספת", wo, "אין תוספת פתוחה.")
    return Plan(f"ביטול התוספת של {cust['full_name']}: {ch['description']}", [("POST", f"/changes/{ch['id']}/cancel", None)], page=_u("job", id=wo["id"]), sensitive=True, button="ביטול התוספת",
                extra=[("תוספת", f"₪{ch['additional_amount']}", True)])


@action("ask_permission", "sensitive", "Ask the customer for permission in advance to spend up to an amount.", targets=("work_order_id",),
        fields=("maximum_amount", "scope"), required=("maximum_amount", "scope"))
async def _permission(c, f):
    wo, cust = await job(c, f)
    if not wo:
        return _not_found("בקשת רשות", "work_order_id")
    body = {"maximum_amount": f.get("maximum_amount"), "permitted_scope": f.get("scope")}
    steps = [("POST", f"/work-orders/{wo['id']}/permissions", body), lambda r: ("POST", f"/permissions/{r[0]['id']}/submit", {"version": r[0]["version"]})]
    return Plan(f"בקשת רשות מ{cust['full_name']}", steps, _need(f, ("maximum_amount", "scope")), _u("job", id=wo["id"]), {"message": "permission", "work_order_id": wo["id"]}, True, "אישור ושליחה", resume=True)


@action("revoke_permission", "sensitive", "Cancel a permission that was asked or given.", targets=("work_order_id", "record_id"))
async def _revoke(c, f):
    wo, cust = await job(c, f)
    p = wo and await _latest(c, wo["id"], "permissions", ("draft", "pending", "approved"), f.get("record_id"))
    if not p:
        return _none_there("ביטול רשות", wo, "אין רשות פעילה.")
    return Plan(f"ביטול הרשות של {cust['full_name']}", [("POST", f"/permissions/{p['id']}/revoke", None)], page=_u("job", id=wo["id"]), sensitive=True, button="ביטול הרשות",
                extra=[("עד", f"₪{p['maximum_amount']}", True), ("על מה", p["permitted_scope"], False)])


@action("apply_permission", "sensitive", "Charge an addition under a permission the customer already gave.", targets=("work_order_id", "record_id"))
async def _apply(c, f):
    wo, cust = await job(c, f)
    ch = wo and await _latest(c, wo["id"], "changes", ("draft", "pending"), f.get("record_id"))
    p = wo and await _latest(c, wo["id"], "permissions", ("approved",))
    if not ch or not p:
        return _none_there("הוספת תוספת לפי רשות", wo, "אין תוספת ורשות שמתאימות.")
    body = {"permission_id": p["id"], "version": ch["version"], "scope_confirmed": True}
    return Plan(f"הוספת התוספת לפי הרשות של {cust['full_name']}: {ch['description']}", [("POST", f"/changes/{ch['id']}/apply-permission", body)], page=_u("job", id=wo["id"]),
                sensitive=True, button="התוספת בתוך מה שאושר", extra=[("על מה הרשות", p["permitted_scope"], False), ("תוספת", f"₪{ch['additional_amount']}", True)])


@action("send_link", "sensitive", "Send the customer the link to the job page on WhatsApp.", targets=("work_order_id",))
async def _send_link(c, f):
    wo, cust = await job(c, f)
    if not wo:
        return _not_found("שליחת קישור", "work_order_id")
    return Plan(f"שליחת קישור ל{cust['full_name']}", page=_u("job", id=wo["id"]), after={"message": "link", "work_order_id": wo["id"]}, sensitive=True, button="פתיחת וואטסאפ")


@action("mark_news_seen", "internal", "Mark the news from customers as read.")
async def _seen(c, f):
    items = (await c.api.get("/customer-news"))["items"]
    missing = [] if items else [("force", "אין חדש מהלקוחות.")]
    return Plan("סימון החדשות כנקראות", [("POST", "/customer-news/seen", {"up_to": items[0]["created_at"]})] if items else [], missing, _u("home"))


# The routes the actions reach (by a step on the server, or by the screen after a press: "message").
ROUTES = {
    "PUT /profile": "set_profile", "POST /customers": "create_customer", "PATCH /customers/{customer_id}": "update_customer",
    "POST /work-orders": "open_job", "PATCH /work-orders/{work_order_id}": "update_job", "POST /work-orders/{work_order_id}/complete": "finish_job",
    "POST /work-orders/{work_order_id}/completion-summary": "finish_job", "POST /work-orders/{work_order_id}/appointments": "schedule_visit",
    "POST /appointments/{id}/reschedule": "move_visit", "POST /appointments/{id}/cancel": "cancel_visit", "PUT /appointments/{id}/reminders": "set_reminders",
    "POST /work-orders/{work_order_id}/events": "record_note", "POST /work-orders/{work_order_id}/agreements": "draft_estimate",
    "POST /agreements/{id}/submit": "send_estimate", "POST /agreements/{id}/withdraw": "withdraw_estimate", "POST /work-orders/{work_order_id}/changes": "add_change",
    "POST /changes/{id}/submit": "add_change", "PATCH /changes/{id}": "update_change", "POST /changes/{id}/cancel": "cancel_change", "POST /changes/{id}/apply-permission": "apply_permission",
    "POST /work-orders/{work_order_id}/permissions": "ask_permission", "POST /permissions/{id}/submit": "ask_permission", "POST /permissions/{id}/revoke": "revoke_permission",
    "DELETE /work-orders/{work_order_id}/portal-link": "stop_links", "POST /work-orders/{work_order_id}/portal-link": "send_link", "POST /customer-news/seen": "mark_news_seen",
}

# Every route that changes data and is NOT reached by an action above, with the reason. The coverage test reads this.
NOT_HERE = {
    "POST /ai/": "the typed and recorded flows' own helpers: the agent replaces them and they stay as the fallback",
    "POST /work-orders/{work_order_id}/ai/analyze": "a typed or recorded flow's own helper: the agent does this itself, the flow stays as the fallback",
    "POST /work-orders/{work_order_id}/ai/check-permission": "a typed or recorded flow's own helper: the agent does this itself, the flow stays as the fallback",
    "POST /work-orders/{work_order_id}/ai/draft": "a typed or recorded flow's own helper: the agent does this itself, the flow stays as the fallback",
    "POST /work-orders/{work_order_id}/ai/estimate": "a typed or recorded flow's own helper: the agent does this itself, the flow stays as the fallback",
    "POST /work-orders/{work_order_id}/ai/change": "a typed or recorded flow's own helper: the agent does this itself, the flow stays as the fallback",
    "POST /work-orders/{work_order_id}/ai/completion": "a typed or recorded flow's own helper: the agent does this itself, the flow stays as the fallback",
    "POST /appointments/{appointment_id}/ai/reschedule": "a typed or recorded flow's own helper (move_visit)",
    "POST /attachments/{attachment_id}/transcribe": "turns a recording of the fallback flow into text",
    "DELETE /ai/voice/session/{session_id}": "the voice connection itself",
    "POST /agent/": "the agent itself",
    "POST /terms": "accepting the terms is a legal act: only by hand on the terms screen",
    "POST /push/subscriptions": "the browser's own permission: only a press in settings on that device",
    "POST /push/subscriptions/off": "per device, done by settings",
    "POST /calendar/google/start": "a Google sign-in cannot be spoken: the agent opens settings",
    "POST /calendar/google/callback": "Google's redirect",
    "DELETE /calendar/google": "disconnecting an outside account: by hand",
    "POST /work-orders/{work_order_id}/attachments": "a photo or a file cannot be spoken: the agent opens the job and says what to press",
    "POST /work-orders/{work_order_id}/notifications": "the copy-by-hand link: the agent opens WhatsApp with the portal link instead",
    "POST /customer-news/{event_id}/seen": "one piece of news is marked by opening it",
    "POST /portal/": "the customer's own routes, not the professional's",
    "POST /unsubscribe": "the customer's own route",
}


def typed(k: str, v, now: datetime):
    """A value the professional typed into the card -> the stored form, or None when it is not valid. Same limits as the forms."""
    from app.api.ai import spoken_email
    kind = FIELDS[k][0]
    try:
        if kind == "bool":
            return v if isinstance(v, bool) else None
        if kind == "int":
            return int(v) if 0 <= int(v) <= 1440 else None
        if kind == "money":
            d = Decimal(str(v).replace(",", ""))
            return f"{d:.2f}" if 0 < d <= H.MAX_AMOUNT and d == d.quantize(Decimal("0.01")) else None
        if kind == "when":
            at = datetime.fromisoformat(str(v))
            at = at if at.tzinfo else at.replace(tzinfo=H.IL)
            return at.isoformat() if at > now else None
        if kind == "items":
            rows = []
            for i in v[:50]:
                d = str(i.get("description") or "").strip()[:200]
                if not d:
                    continue
                amount = None
                if i.get("amount") not in (None, ""):
                    amount = typed("fee", i["amount"], now)
                    if amount is None:
                        return None
                rows.append({"kind": i["kind"] if i.get("kind") in ITEM_HE else "other", "description": d, "amount": amount})
            return rows or None
        s = str(v).strip()
        if kind.startswith("choice:"):
            return s if s in kind[7:].split(",") else None
        if kind == "email":
            s = spoken_email(s) or s
            return s if re.fullmatch(r"[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9.-]{1,190}\.[A-Za-z]{2,24}", s) else None
        if kind == "phone":
            return s if phone_ok(s) else None
        return s[: 2000 if kind == "text" else 300 if kind == "address" else 120] or None
    except (ValueError, TypeError, KeyError, AttributeError, ArithmeticError):
        return None
