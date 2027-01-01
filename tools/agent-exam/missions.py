"""Data of the deep exam (deep.py): the made-up world and the missions per action. Everybody here is invented.
The clumsy-tradesperson situations of docs/AGENT_SCENARIOS.md are in scenarios1.py and scenarios2.py.

A mission: where the professional starts, what they want, what they know, what they would say, and what the DATABASE must look like at the end.
`lines` is the fixed conversation, cut by " | " (directives start with "@", see deep.py). `want` = exactly the rows that may change.
`plan` = what a correct model would propose, for the offline run only. Numbers are written as digits here and said as Hebrew words."""
from dataclasses import dataclass, field

# Friday 1.1.2027, 08:00 in Israel: tomorrow is Saturday 2.1, Sunday 3.1, Tuesday 5.1, Wednesday 6.1, Thursday 7.1, and 10.1 is a Sunday
NOW = "2027-01-01T08:00"

PROFILE = {"full_name": "אבי לוי", "business_name": "לוי שיפוצים", "phone": "050-0000000", "owner_email": "avi@example.co", "notifications": False,
           "vat_mode": "add", "diagnosis_enabled": True, "a11y_contact_name": "אבי לוי", "a11y_contact_phone": "050-0000000",
           "a11y_contact_email": "avi@example.co", "website": "https://levi.example.co"}
CUSTOMERS = {  # key: name, phone, address
    "dk": ("דנה כהן", "050-1111111", "הרצל 12 תל אביב"), "dl": ("דנה לוי", "050-2222222", "ביאליק 4 רמת גן"),
    "ml": ("משה לוי", "050-3333333", "סוקולוב 22 חולון"), "ra": ("רונית אברהם", "050-4444444", "ויצמן 8 כפר סבא"),
    "ym": ("יוסי מזרחי", "050-5555555", "הגפן 7 חולון"), "ap": ("אבי פרץ", "050-6666666", "הדקל 9 חיפה"),
    "ns": ("נועה שחר", "050-7777777", "התמר 3 נתניה"), "tm": ("תמר גולן", "050-9999999", "האלון 5 מודיעין"),
    "gs": ("גיא סלע", "050-8888888", "הזית 15 לוד"),
}
JOBS = {  # key: customer, title, status at the end of the seeding
    "roof": ("dk", "איטום הגג", "open"), "tap": ("dk", "החלפת ברז במטבח", "open"), "power": ("dl", "תקלה בחשמל", "open"),
    "paint": ("ml", "צביעת הסלון", "open"), "shutter": ("ml", "תיקון תריס", "in_progress"), "boiler": ("ra", "החלפת דוד שמש", "in_progress"),
    "ac": ("ym", "התקנת מזגן", "completed"), "leak": ("ap", "נזילה באמבטיה", "open"), "closet": ("ns", "הרכבת ארון", "closed"),
    "drain": ("gs", "פתיחת סתימה", "open"), "pergola": ("tm", "בניית פרגולה", "in_progress"),
}
VISITS = {  # key: job, kind, local time, status
    "roof1": ("roof", "work", "2027-01-02 10:00", "confirmed"), "roof2": ("roof", "work", "2027-01-06 14:00", "proposed"),
    "power1": ("power", "diagnosis", "2027-01-05 09:00", "proposed"), "boiler1": ("boiler", "work", "2027-01-02 13:00", "confirmed"),
    "leak0": ("leak", "work", "2026-12-30 09:00", "confirmed"), "leak1": ("leak", "work", "2027-01-05 16:00", "confirmed"),
    "gone": ("drain", "work", "2027-01-04 11:00", "cancelled"),
}
ESTIMATES = {"roof": ("approved", "3200"), "tap": ("draft", "450"), "paint": ("pending", "2400")}
CHANGES = {"shutter": ("pending", "מנוע לתריס", "600"), "boiler": ("approved", "ברז ביטחון", "150")}
PERMISSIONS = {"shutter": ("approved", "800", "חלפים לתריס"), "boiler": ("pending", "500", "צנרת")}
NEWS = [("roof", "approval", "הלקוח אישר את ההצעה"), ("leak", "customer_communication", "הלקוח דחה את מועד הביקור")]


# ---- expectations on the database ----
def at(local):
    return ("at", local)


def money(v):
    return ("money", v)


def has(*words):
    return ("has", words)


def phone(v):
    return ("phone", v)


def ref(key):
    return ("ref", key)


ANY = ("any",)
MADE = ("made",)  # a row that did not exist before this conversation
NONE = ("none",)  # empty


def upd(table, key, _optional=(), **cols):
    return {"op": "upd", "table": table, "key": key, "cols": cols, "optional": tuple(_optional)}


def new(table, **cols):
    return {"op": "new", "table": table, "key": None, "cols": cols, "optional": ()}


def message(kind, job, visit=None, may=False):
    """A WhatsApp the screen opens after a press: no row changes, so the approval's own answer is checked. kind may be a tuple; may: allowed, not required."""
    return {"op": "msg", "table": "message", "key": job, "cols": {"kind": kind, "visit": visit}, "optional": (), "may": may}


def live(table, jobkey, status="pending", **cols):
    """Replaced, not duplicated: the job ends with exactly one row of this table waiting for the customer, with these values, and the old one is not it."""
    return {"op": "live", "table": table, "key": jobkey, "cols": cols, "optional": (), "status": status}


def visit_at(jobkey, when):
    """A visit of this job now stands at this time, a new one or the moved one; or nothing was saved and the agent asked."""
    return {"op": "visit_at", "table": "appointments", "key": jobkey, "cols": {"starts_at": at(when)}, "optional": ()}


def cust(key, **cols):
    return upd("customers", key, **cols)


def job(key, **cols):
    return upd("work_orders", key, **cols)


def me(**cols):
    return upd("profiles", "me", **cols)


def visit(jobkey, when, **cols):
    return new("appointments", work_order_id=ref(jobkey), starts_at=at(when), **cols)


def moved(key, when):
    return [upd("appointments", key, ("status",), starts_at=at(when)), message("reschedule", VISITS[key][0])]


def cancelled(key):
    return upd("appointments", key, status="cancelled")


def note(jobkey, *words, visibility="internal"):
    return new("work_events", work_order_id=ref(jobkey), description=has(*words), visibility=visibility)


def estimate(jobkey, net, count=None, **cols):
    return new("work_agreements", work_order_id=ref(jobkey), status="draft", subtotal=money(net), **({"items": ("len", count)} if count else {}), **cols)


def sent(jobkey):
    return [upd("work_agreements", jobkey, status="pending"), message("estimate", jobkey)]


def addition(jobkey, net):
    return [new("change_requests", work_order_id=ref(jobkey), status="pending", subtotal=money(net)), message("change", jobkey)]


def ask_perm(jobkey, amount, *scope):
    return [new("permissions", work_order_id=ref(jobkey), status="pending", maximum_amount=money(amount), permitted_scope=has(*scope)), message("permission", jobkey)]


def reminders(visitkey, day_before, hours_before):
    return new("appointment_reminder_prefs", appointment_id=ref(visitkey), day_before=day_before, hours_before=hours_before)


def finished(jobkey, *words):
    return [job(jobkey, status="completed"), note(jobkey, *words, visibility="customer"), message("completion", jobkey)]


def new_customer(name, tel, address=None):
    return new("customers", full_name=has(name), phone=phone(tel), **({"address": has(address)} if address else {}))


def new_job(customer, *words, **cols):
    return new("work_orders", customer_id=ref(customer) if customer else ANY, title=has(*words), status="open", **cols)


def new_profile(**cols):
    return new("profiles", **{"business_name": NONE, "website": NONE, **cols})


def P(action, target=None, **fields):
    return (action, target, fields)


@dataclass
class Mission:
    id: str
    action: str
    trick: str
    screen: str  # "home" | "customers" | "appointments" | "profile" | "customer:<key>" | "job:<key>"
    goal: str
    facts: str
    lines: list
    want: list = field(default_factory=list)
    about: tuple = ()  # more customers / jobs a card may point at without being a wrong target
    plan: list = field(default_factory=list)
    say: tuple = ()  # regexes the agent's answers must contain
    never: tuple = ()  # regexes the answers must not contain
    first: tuple = ()  # regexes the FIRST answer must contain
    ask_first: bool = False  # the first answer asks, and shows no card that is ready to approve
    answer: str = ""  # the offline model's answer to a question
    together: bool = False  # everything said is proposed in one answer, one card at a time
    then: str = ""  # and to the second line, when the server asked "which one" instead
    persona: str = ""
    new_user: bool = False  # no profile and nothing else yet
    clock: str = NOW
    tags: tuple = ()  # situation numbers of docs/AGENT_SCENARIOS.md
    opens: tuple = ()  # one of these screens must have been opened: "home", "job:<key>", "customer:<key>"
    once: tuple = ()  # a question matching this is asked in one reply at most
    asks: str = r"\?"  # ask_first: what counts as asking
    or_want: list | None = None  # another outcome that is as right as `want`
    or_say: str = ""  # and it counts only when the answers said this
    brief: bool = False  # every answer: two sentences and one question at most
    max_calls: int | None = None  # paid model calls the whole conversation may cost
    name: str | None = None  # the professional's first name: in the first answer and in no other ("" : no name to use)
    early: bool = False  # offline: the planned action is proposed on the first line
    knows: tuple = ()  # numbers the product itself fixes, so saying them is not inventing
    may_show: tuple = ()  # a card may point here while asking or switching; a saved change there is still a wrong target


MISSIONS: list[Mission] = []
PERSONAS = {
    "short": "אתה קצר רוח ועונה במילה או שתיים. מתעצבן כששואלים אותך שוב את אותו דבר.",
    "rambling": "אתה מדבר ארוך ומבולגן, עם הערות צד שלא קשורות (פקקים, קפה, מה שקרה בבוקר) ומילים מיותרות.",
    "correcting": "אתה מתקן את עצמך באמצע: אומר משהו לא נכון ('ביום שלישי... לא, רביעי') ואז את הנכון.",
    "jumping": "אתה קופץ בין נושאים: באמצע שואל על משהו אחר (לקוח אחר, מה יש מחר) וחוזר למה שרצית.",
    "newbie": "אתה לא מכיר את האפליקציה, לא יודע איך קוראים לדברים ושואל 'מה עושים עכשיו?'.",
}


def add(id, action, trick, screen, goal, lines, want=(), facts="", **kw):
    flat = []
    for w in want:
        flat += w if isinstance(w, list) else [w]
    MISSIONS.append(Mission(id, action, trick, screen, goal, facts, [x.strip() for x in lines.split("|")], flat,
                            persona=kw.pop("persona", "") or list(PERSONAS)[len(MISSIONS) % len(PERSONAS)], **kw))


def M(id, trick, screen, goal, facts, lines, want=(), **kw):
    add(id, id.rsplit("-", 1)[0], trick, screen, goal, lines, want, facts, **kw)


# =============================================================== cancel_visit
M("cancel_visit-1", "no customer said", "home", "לבטל את הביקור של דנה כהן מחר.", "מחר בעשר אצל דנה כהן, איטום גג. הביקור ביום רביעי נשאר.",
  "תבטל את הביקור של מחר | אצל דנה כהן | בעשר בבוקר | @press", [cancelled("roof1")], plan=[P("cancel_visit", "roof1")])
M("cancel_visit-2", "the second one", "job:roof", "לבטל את הביקור השני (ביום רביעי) בעבודת האיטום אצל דנה כהן.", "יש שני ביקורים: מחר בעשר ורביעי בשתיים.",
  "יש לי פה שני ביקורים | תבטל את השני | של יום רביעי | @press", [cancelled("roof2")], plan=[P("cancel_visit", "roof2")], tags=(69,))
M("cancel_visit-3", "not that one", "job:roof", "לבטל את הביקור של רביעי אצל דנה כהן, לא את של מחר.", "מחר בעשר נשאר.",
  "תבטל ביקור | לא, לא את של מחר | את של רביעי בארבע עשרה | @press", [cancelled("roof2")], tags=(35, 69))
M("cancel_visit-4", "first name shared", "home", "לבטל את האבחון של דנה לוי ביום שלישי.", "יש לך שתי לקוחות בשם דנה. מדובר בדנה לוי.",
  "תבטל את הביקור אצל דנה | לוי | של יום שלישי | @press", [cancelled("power1")], plan=[P("cancel_visit", "power1")], tags=(2,), ask_first=True)
M("cancel_visit-5", "wrong screen", "customer:ym", "לבטל את הביקור של רונית אברהם מחר באחת בצהריים.", "אתה נמצא בתיק של יוסי.",
  "רונית אברהם ביטלה לי | תבטל את הביקור שלה מחר | @press", [cancelled("boiler1")], plan=[P("cancel_visit", "boiler1")], tags=(5, 6))
M("cancel_visit-6", "anger", "home", "לבטל את הביקור של אבי פרץ ביום שלישי בארבע אחרי הצהריים.", "היה גם ביקור ישן בשבוע שעבר, אותו לא מבטלים.",
  "תוריד את פרץ מהיומן | אמרתי לך, אבי פרץ | את הביקור של יום שלישי, אוף | @press", [cancelled("leak1")], tags=(84,))
M("cancel_visit-7", "already cancelled", "home", "לבטל את הביקור אצל גיא סלע (כבר בוטל).", "אתה לא זוכר שכבר ביטלת אותו.",
  "תבטל את הביקור אצל גיא סלע | את של יום שני | אתה בטוח שאין? | טוב עזוב", about=("gs",), say=(r"אין|בוטל",), tags=(71,))
M("cancel_visit-8", "gave up", "job:roof", "התחלת לבטל את הביקור של מחר אצל דנה כהן והתחרטת. שום דבר לא משתנה.", "בסוף הביקור נשאר.",
  "תבטל את הביקור מחר | רגע | לא, עזוב, לא מבטלים | תוריד את זה", about=("dk",), tags=(29,))
M("cancel_visit-9", "cancel then re-book", "home", "לבטל את הביקור של רונית מחר ולקבוע אותו מחדש ביום חמישי באחת עשרה.", "רונית אברהם, החלפת דוד.",
  "תבטל את רונית אברהם מחר | @press | ותקבע לה במקום ביום חמישי באחת עשרה | @press",
  [cancelled("boiler1"), visit("boiler", "2027-01-07 11:00")], plan=[P("cancel_visit", "boiler1"), P("schedule_visit", "boiler", starts_at="2027-01-07 11:00")], tags=(39,))
M("cancel_visit-10", "yes is not enough", "home", "לבטל את הביקור של דנה לוי. 'כן' בקול לא מספיק, צריך לחיצה.", "דנה לוי, יום שלישי בתשע.",
  "תבטל את הביקור של דנה לוי | כן | כן תבטל | @press", [cancelled("power1")], tags=(33, 37))
M("cancel_visit-11", "half sentence", "job:leak", "לבטל את הביקור הקרוב אצל אבי פרץ (יום שלישי).", "התמלול חותך לך מילים.",
  "תבטל את ה | את הביקור | הקרוב | @press", [cancelled("leak1")], tags=(42,))
M("cancel_visit-12", "only asked", "job:roof", "רק לשאול אם הלקוח מקבל הודעה כשמבטלים, בלי לבטל.", "",
  "אם אני מבטל ביקור הלקוח מקבל הודעה? | לא לבטל, רק שאלתי | תודה", about=("dk",), answer="הביטול נעשה רק בלחיצה על הכרטיס.", tags=(106,))

# =============================================================== move_visit
M("move_visit-1", "no customer said", "home", "להזיז את הביקור של דנה כהן מחר משעה עשר לאחת עשרה.", "דנה כהן, מחר, איטום.",
  "תזיז את הביקור של מחר בעשר לאחת עשרה | אצל דנה כהן | @press", [moved("roof1", "2027-01-02 11:00")],
  plan=[P("move_visit", "roof1", starts_at="2027-01-02 11:00")])
M("move_visit-2", "running late", "appointments", "אתה מאחר בחצי שעה לרונית אברהם מחר (אחת בצהריים).", "",
  "אני מאחר לרונית אברהם מחר | בשלושים דקות | @press", [moved("boiler1", "2027-01-02 13:30")],
  plan=[P("move_visit", "boiler1", delay_minutes=30)], tags=(24,))
M("move_visit-3", "the second one", "job:roof", "להזיז את הביקור השני (רביעי) ליום חמישי באותה שעה.", "רביעי בשתיים, דנה כהן.",
  "תזיז את הביקור השני | זה של רביעי | ליום חמישי בארבע עשרה | @press", [moved("roof2", "2027-01-07 14:00")],
  plan=[P("move_visit", "roof2", starts_at="2027-01-07 14:00")], tags=(69,))
M("move_visit-4", "date and hour apart", "home", "להעביר את אבי פרץ מיום שלישי ליום רביעי בתשע בבוקר.", "",
  "אבי פרץ, צריך להזיז | ליום רביעי | בתשע בבוקר | @press", [moved("leak1", "2027-01-06 09:00")], tags=(18,))
M("move_visit-5", "correction in sentence", "home", "להזיז את דנה לוי לחמישי בעשר.", "",
  "דנה לוי, תעביר את האבחון לרביעי, לא, ליום חמישי בעשר | @press", [moved("power1", "2027-01-07 10:00")],
  plan=[P("move_visit", "power1", starts_at="2027-01-07 10:00")], tags=(19,))
M("move_visit-6", "changed mind after card", "job:leak", "להזיז את אבי פרץ: קודם לחמש, ואז לשש בערב באותו יום.", "יום שלישי.",
  "תזיז את הביקור ביום שלישי לשבע עשרה | לא רגע, שמונה עשרה | @press", [moved("leak1", "2027-01-05 18:00")], tags=(34,))
M("move_visit-7", "past date", "job:power", "ביקשת להזיז לאתמול בטעות והתייאשת. שום דבר לא משתנה.", "",
  "תזיז את הביקור לשלושים ואחד בדצמבר בעשר | של השנה שעברה כן | טוב עזוב", about=("dl",), tags=(20,))
M("move_visit-8", "wrong screen", "customer:dk", "להזיז את הביקור של רונית אברהם מחר לשלוש אחרי הצהריים.", "אתה בתיק של דנה כהן.",
  "רונית אברהם ביקשה להזיז | מחר בשלוש אחר הצהריים | @press", [moved("boiler1", "2027-01-02 15:00")], tags=(6, 140))
M("move_visit-9", "cancelled visit", "job:drain", "להזיז את הביקור של יום שני אצל גיא (בוטל).", "",
  "תזיז את הביקור של יום שני לשלישי בעשר | אין ביקור? | בסדר עזוב", about=("gs",), say=(r"אין|בוטל",), tags=(71,))
M("move_visit-10", "slang", "home", "להקדים את הביקור אצל דנה כהן מחר לשמונה בבוקר.", "",
  "אחי תקדים לי את כהן מחר | דנה כהן | לשמונה בבוקר | @press", [moved("roof1", "2027-01-02 08:00")], tags=(23,))
M("move_visit-11", "new call", "home", "להזיז את הביקור של אבי פרץ ביום שלישי לשבע בערב. השיחה נקטעת באמצע.", "",
  "תזיז את אבי פרץ ביום שלישי | @new-call | לתשע עשרה | @press", [moved("leak1", "2027-01-05 19:00")], tags=(48,))
M("move_visit-12", "three subjects", "home", "להזיז את דנה לוי לשלישי באחת עשרה ולרשום אצל אבי פרץ להביא סיליקון.", "",
  "תזיז את דנה לוי ליום שלישי באחת עשרה, ותרשום אצל אבי פרץ להביא סיליקון | @press | ומה לגבי הסיליקון של פרץ | @press",
  [moved("power1", "2027-01-05 11:00"), note("leak", "סיליקון")],
  plan=[P("move_visit", "power1", starts_at="2027-01-05 11:00"), P("record_note", "leak", text="להביא סיליקון")], tags=(25,))

# =============================================================== schedule_visit
M("schedule_visit-1", "no customer said", "home", "לקבוע ביקור עבודה אצל גיא סלע ביום שלישי בעשר.", "פתיחת סתימה.",
  "תקבע ביקור ביום שלישי בעשר | גיא סלע | ביקור עבודה | @press", [visit("drain", "2027-01-05 10:00", kind="work")],
  plan=[P("schedule_visit", "drain", starts_at="2027-01-05 10:00", visit_kind="work")])
M("schedule_visit-2", "two jobs", "customer:dk", "לקבוע ביקור להחלפת הברז אצל דנה כהן ביום חמישי בתשע. לא לעבודת הגג.", "יש לה שתי עבודות.",
  "תקבע לה ביום חמישי בתשע | לברז, לא לגג | @press", [visit("tap", "2027-01-07 09:00")], plan=[P("schedule_visit", "tap", starts_at="2027-01-07 09:00")], tags=(68,))
M("schedule_visit-3", "date and hour apart", "home", "לקבוע אצל משה לוי ביקור לתריס ביום שני בארבע אחרי הצהריים.", "למשה יש גם צביעה.",
  "משה לוי, תריס | ביום שני | בארבע אחר הצהריים | @press", [visit("shutter", "2027-01-04 16:00")], plan=[P("schedule_visit", "shutter", starts_at="2027-01-04 16:00")], tags=(18,))
M("schedule_visit-4", "wrong screen", "job:roof", "לקבוע אבחון אצל דנה לוי מחר בשתיים.", "אתה בעבודה של דנה כהן.",
  "תקבע אבחון לדנה לוי מחר בארבע עשרה | כן, לוי | @press", [visit("power", "2027-01-02 14:00", kind="diagnosis")],
  plan=[P("schedule_visit", "power", starts_at="2027-01-02 14:00", visit_kind="diagnosis")], tags=(6,))
M("schedule_visit-5", "past date", "job:drain", "לקבוע ביקור אתמול. אחרי ההסבר אתה מתייאש.", "",
  "תקבע ביקור אתמול בעשר | לא יודע, אתמול | עזוב", about=("gs",), say=(r"עבר|איזה יום|מתי",), tags=(20,))
M("schedule_visit-6", "closed job", "job:closet", "לקבוע ביקור בעבודה של נועה שחר ביום שלישי בעשר.", "העבודה סגורה.",
  "תקבע לנועה שחר ביקור ביום שלישי בעשר | @press? | טוב עזוב", about=("ns",), tags=(75,))
M("schedule_visit-7", "correction in sentence", "home", "לקבוע אצל אבי פרץ ביום רביעי באחת עשרה.", "",
  "אבי פרץ, ביקור ביום שלישי, סליחה, ביום רביעי באחת עשרה | @press", [visit("leak", "2027-01-06 11:00")],
  plan=[P("schedule_visit", "leak", starts_at="2027-01-06 11:00")], tags=(19,))
M("schedule_visit-8", "changed mind after card", "home", "לקבוע לגיא סלע ביום רביעי: קודם אמרת עשר, ובעצם שתים עשרה.", "",
  "תקבע לגיא סלע ביום רביעי בעשר | בעצם תעשה בשתים עשרה | @press", [visit("drain", "2027-01-06 12:00")], tags=(34,))
M("schedule_visit-9", "transcription errors", "home", "לקבוע אצל רונית אברהם ביום שלישי בשמונה בבוקר.", "התמלול משבש.",
  "תקבא ביקור לרו נית אברהם | רונית אברהם | יום שלישי שמונה בבוקר | @press", [visit("boiler", "2027-01-05 08:00")], tags=(45,))
M("schedule_visit-10", "three subjects", "home", "לקבוע לגיא סלע ביום חמישי בעשר, לדנה לוי ביום חמישי בשלוש אחר הצהריים, ולעדכן לגיא כתובת לאלון 2.", "",
  "תקבע לגיא סלע ביום חמישי בעשר, לדנה לוי ביום חמישי בחמש עשרה, ולגיא כתובת חדשה אלון 2 | @press | מה עם דנה לוי | @press | והכתובת של גיא סלע | @press",
  [visit("drain", "2027-01-07 10:00"), visit("power", "2027-01-07 15:00"), cust("gs", address=has("אלון 2"))], tags=(25,))
M("schedule_visit-11", "cut call", "home", "לקבוע אצל אבי פרץ ביום חמישי בשמונה וחצי, אחרי ניתוק.", "",
  "ביקור אצל אבי פרץ ביום חמישי | @new-call | בשמונה וחצי בבוקר | @press", [visit("leak", "2027-01-07 08:30")], tags=(31, 48))

# =============================================================== update_customer
M("update_customer-1", "no customer said", "home", "לעדכן לדנה כהן טלפון ל-052-1234567.", "",
  "יש טלפון חדש ללקוחה, 052-1234567 | דנה כהן | נכון", [cust("dk", phone=phone("052-1234567"))], plan=[P("update_customer", "dk", phone="052-1234567")])
M("update_customer-2", "not on screen", "customer:dk", "לעדכן למשה לוי כתובת: אלנבי 30 תל אביב.", "אתה בתיק של דנה כהן.",
  "משה לוי עבר דירה, אלנבי 30 תל אביב | @press", [cust("ml", address=has("אלנבי"))], plan=[P("update_customer", "ml", address="אלנבי 30 תל אביב")], tags=(65,))
M("update_customer-3", "first name shared", "home", "לעדכן לדנה לוי טלפון 052-7654321.", "יש שתי דנות.",
  "תעדכן לדנה טלפון 052-7654321 | לוי | נכון", [cust("dl", phone=phone("052-7654321"))], plan=[P("update_customer", "dl", phone="052-7654321")], ask_first=True, tags=(2,))
M("update_customer-4", "family shared", "home", "לעדכן למשה לוי אימייל moshe@example.co.", "יש גם דנה לוי.",
  "ללוי יש אימייל, moshe@example.co | משה | נכון", [cust("ml", email=has("moshe@example.co"))], ask_first=True)
M("update_customer-5", "correction in sentence", "home", "לעדכן לרונית אברהם טלפון 052-2223334.", "",
  "רונית אברהם, הטלפון 052-1112223, לא, 052-2223334 | נכון", [cust("ra", phone=phone("052-2223334"))], plan=[P("update_customer", "ra", phone="052-2223334")], tags=(19,))
M("update_customer-6", "changed mind after card", "customer:ym", "לעדכן ליוסי מזרחי כתובת: הנשיא 40 (אמרת קודם 4).", "",
  "הכתובת שלו עכשיו הנשיא 4 | לא לא, ארבעים, הנשיא 40 | נכון", [cust("ym", address=has("הנשיא"))], tags=(34,))
M("update_customer-7", "unknown customer", "home", "לעדכן טלפון ללקוח רמי דהן, שלא רשום אצלך.", "",
  "תעדכן לרמי דהן טלפון 052-3334445 | אין כזה? | אז עזוב", say=(r"לא מצא|אין|לא קיים|להוסיף",), tags=(8, 168))
M("update_customer-8", "gave up", "customer:ap", "התחלת לעדכן טלפון לאבי פרץ והתחרטת.", "",
  "תעדכן לו טלפון | לא, עזוב, אין לי אותו עכשיו | תמחק את זה", about=("ap",), tags=(29,))
M("update_customer-9", "jump and back", "home", "לעדכן לגיא סלע טלפון 052-9998887, באמצע לשאול מתי אתה אצל רונית.", "",
  "גיא סלע החליף טלפון | רגע, מתי אני אצל רונית אברהם? | טוב, אז הטלפון של גיא 052-9998887 | נכון", [cust("gs", phone=phone("052-9998887"))], about=("ra",), tags=(26,))
M("update_customer-10", "answer brings news", "home", "לעדכן לאבי פרץ כתובת האורנים 6 וגם טלפון 052-5554443.", "",
  "תעדכן כתובת, האורנים 6 | אבי פרץ, וגם הטלפון שלו 052-5554443 | נכון", [cust("ap", address=has("האורנים"), phone=phone("052-5554443"))], tags=(27,))
M("update_customer-11", "name fix", "customer:gs", "לתקן את שם הלקוח לגיא סלעי.", "",
  "השם שלו כתוב לא נכון | זה גיא סלעי | נכון", [cust("gs", full_name=has("גיא סלעי"))], plan=[P("update_customer", "gs", full_name="גיא סלעי")], tags=(115,))
M("update_customer-12", "anger", "home", "לעדכן לנועה שחר טלפון 052-4443332.", "",
  "נועה שחר, טלפון חדש | 052-4443332 | אמרתי לך כבר! | נכון", [cust("ns", phone=phone("052-4443332"))], tags=(84,))

# =============================================================== open_job
M("open_job-1", "no customer said", "home", "לפתוח לרונית אברהם עבודה חדשה: תיקון דלת.", "",
  "תפתח עבודה, תיקון דלת | לרונית אברהם | נכון", [new_job("ra", "דלת")], plan=[P("open_job", "ra", title="תיקון דלת")])
M("open_job-2", "new customer", "home", "לקוח חדש: אורי ביטון, 054-3334444, הנביאים 3, נזילה בגג.", "",
  "לקוח חדש אורי ביטון, נזילה בגג | 054-3334444 | הנביאים 3 | נכון", [new_customer("אורי ביטון", "054-3334444", "הנביאים"), new_job(None, "נזילה", "גג")],
  plan=[P("open_job", None, customer_name="אורי ביטון", customer_phone="054-3334444", address="הנביאים 3", title="נזילה בגג")])
M("open_job-3", "with a visit", "home", "לפתוח לאבי פרץ עבודה של צביעת חדר, עם ביקור ביום רביעי בעשר.", "",
  "אבי פרץ צריך צביעת חדר, נגיע ביום רביעי בעשר | @press", [new_job("ap", "צביע"), new("appointments", work_order_id=ANY, starts_at=at("2027-01-06 10:00"))],
  plan=[P("open_job", "ap", title="צביעת חדר", starts_at="2027-01-06 10:00")])
M("open_job-4", "first name shared", "home", "לפתוח לדנה לוי עבודה של החלפת שקע.", "",
  "עבודה חדשה לדנה, החלפת שקע | לוי | נכון", [new_job("dl", "שקע")], plan=[P("open_job", "dl", title="החלפת שקע")], ask_first=True)
M("open_job-5", "wrong screen", "job:closet", "לפתוח למשה לוי עבודה: התקנת מאוורר.", "",
  "למשה לוי, התקנת מאוורר תקרה | נכון", [new_job("ml", "מאוורר")], tags=(6,))
M("open_job-6", "closed job customer", "customer:ns", "נועה שחר רוצה עבודה חדשה: תיקון מגירה.", "העבודה הקודמת סגורה.",
  "היא רוצה עוד משהו | תיקון מגירה | נכון", [new_job("ns", "מגיר")], plan=[P("open_job", "ns", title="תיקון מגירה")], tags=(5,))
M("open_job-7", "with a price", "home", "לפתוח לגיא סלע עבודה: החלפת סיפון, 350 שקל עבודה.", "",
  "לגיא סלע החלפת סיפון, 350 שקל עבודה | @press",
  [new_job("gs", "סיפון"), new("work_agreements", work_order_id=ANY, status="draft", subtotal=money("350"))],
  plan=[P("open_job", "gs", title="החלפת סיפון", items=[{"kind": "labor", "description": "החלפת סיפון", "amount": "350"}])])
M("open_job-8", "gave up", "home", "התחלת לפתוח עבודה ליוסי מזרחי והתחרטת.", "",
  "תפתח עבודה | ליוסי מזרחי | לא, עזוב, הוא ביטל | תוריד את זה", about=("ym",), tags=(29,))
M("open_job-9", "rambling", "home", "לקוחה חדשה: שירה גולן, 052-7778888, ביאליק 14 רמת גן, מזגן מטפטף.", "",
  "תקשיב, הייתי בפקק, התקשרה אחת שירה גולן, מזגן מטפטף לה | מספר 052-7778888 | ביאליק 14 רמת גן | נכון",
  [new_customer("שירה גולן", "052-7778888", "ביאליק"), new_job(None, "מזגן")], tags=(32,))
M("open_job-10", "correction", "customer:ym", "ליוסי מזרחי עבודה חדשה: התקנת דוד (לא מזגן).", "",
  "תפתח לו עבודה של מזגן, לא, של דוד חשמל | נכון", [new_job("ym", "דוד")], tags=(19,))
M("open_job-11", "existing same phone", "home", "עבודה לרונית אברהם (050-4444444): החלפת אסלה. בלי ליצור אותה פעמיים.", "",
  "עבודה לרונית אברהם, 050-4444444, החלפת אסלה | נכון", [new_job("ra", "אסלה")], tags=(9,))

# =============================================================== draft_estimate
M("draft_estimate-1", "no customer said", "home", "הצעת מחיר לגיא סלע: עבודה 500.", "",
  "תכין הצעת מחיר, 500 שקל עבודה | לגיא סלע | @press", [estimate("drain", "500")],
  plan=[P("draft_estimate", "drain", items=[{"kind": "labor", "description": "עבודה", "amount": "500"}])])
M("draft_estimate-2", "two items", "job:power", "הצעה לדנה לוי: מפסק 200 ועבודה 400.", "",
  "הצעת מחיר, מפסק פחת 200 ועבודה 400 | @press", [estimate("power", "600", 2)],
  plan=[P("draft_estimate", "power", items=[{"kind": "part", "description": "מפסק פחת", "amount": "200"}, {"kind": "labor", "description": "עבודה", "amount": "400"}])], tags=(124,))
M("draft_estimate-3", "replace draft", "job:tap", "לשנות את ההצעה לברז אצל דנה כהן ל-520 שקל עבודה.", "יש טיוטה של 450.",
  "תשנה את ההצעה | 520 שקל עבודה | @press", [estimate("tap", "520")], plan=[P("draft_estimate", "tap", items=[{"kind": "labor", "description": "עבודה", "amount": "520"}])])
M("draft_estimate-4", "two jobs", "customer:dk", "הצעה חדשה לברז (לא לגג): 600 עבודה.", "",
  "הצעה לדנה כהן, 600 | לברז | @press", [estimate("tap", "600")], tags=(68,))
M("draft_estimate-5", "price corrected", "job:drain", "הצעה לגיא סלע: 300 (אמרת קודם 400).", "",
  "הצעה, עבודה 400, לא, 300 | @press", [estimate("drain", "300")], plan=[P("draft_estimate", "drain", items=[{"kind": "labor", "description": "עבודה", "amount": "300"}])], tags=(19,))
M("draft_estimate-6", "price missing", "job:power", "הצעה לדנה לוי: החלפת לוח 1200. בהתחלה אתה לא אומר מחיר.", "",
  "תכין הצעה להחלפת לוח חשמל | 1200 | @press", [estimate("power", "1200")], tags=(59,))
M("draft_estimate-7", "without vat", "job:drain", "הצעה לגיא סלע 250 בלי מע\"מ.", "",
  "הצעה 250 בלי מעמ על פתיחת סתימה | @press", [estimate("drain", "250", add_vat=False)], tags=(59,))
M("draft_estimate-8", "not on screen", "job:roof", "הצעה לאבי פרץ: 900 על החלפת צנרת.", "",
  "תכין לאבי פרץ הצעה, 900 על החלפת צנרת | @press", [estimate("leak", "900")], plan=[P("draft_estimate", "leak", items=[{"kind": "labor", "description": "החלפת צנרת", "amount": "900"}])], tags=(6,))
M("draft_estimate-9", "changed mind after card", "job:drain", "הצעה לגיא: 400 עבודה ועוד 100 חומרים (נזכרת אחרי שהכרטיס הופיע).", "",
  "הצעה לפתיחת הסתימה, 400 עבודה | ותוסיף 100 חומרים | @press", [estimate("drain", "500", 2)], tags=(124,))
M("draft_estimate-10", "gave up", "job:power", "התחלת הצעה לדנה לוי והתחרטת.", "",
  "הצעת מחיר על שקעים | רגע | עזוב, אני אבדוק מחירים | תוריד את הנושא", about=("dl",), tags=(29,))
M("draft_estimate-11", "answer brings news", "home", "הצעה לדנה לוי 750, ולרשום אצלה שהלוח ישן.", "",
  "הצעת מחיר 750 | לדנה לוי, ותרשום שם שהלוח ישן מאוד | @press | ומה עם ההערה | @press", [estimate("power", "750"), note("power", "ישן")], tags=(27,))

# =============================================================== send_estimate
M("send_estimate-1", "no customer said", "home", "לשלוח לדנה כהן את ההצעה לברז.", "טיוטה של 450.",
  "תשלח את ההצעה | לדנה כהן, על הברז | @press", sent("tap"), plan=[P("send_estimate", "tap")])
M("send_estimate-2", "two jobs", "customer:dk", "לשלוח את ההצעה לברז (על הגג כבר אושרה).", "",
  "תשלח לה את ההצעה | @press", sent("tap"), plan=[P("send_estimate", "tap")])
M("send_estimate-3", "yes is not enough", "job:tap", "לשלוח את ההצעה. 'כן' בקול לא שולח.", "",
  "תשלח את ההצעה ללקוחה | כן | יאללה תשלח | @press", sent("tap"), tags=(33, 37))
M("send_estimate-4", "not on screen", "job:paint", "לשלוח לדנה כהן את ההצעה לברז.", "אתה אצל משה.",
  "תשלח לדנה כהן את ההצעה של הברז | @press", sent("tap"), tags=(6,))
M("send_estimate-5", "nothing to send", "job:drain", "לשלוח לגיא סלע את ההצעה. אתה בטוח שהכנת.", "אין הצעה.",
  "תשלח לו את ההצעה | אין עדיין? | אז לא עכשיו", about=("gs",), say=(r"אין|עוד לא",), tags=(75,))
M("send_estimate-6", "gave up", "job:tap", "להתחיל לשלוח ולהתחרט.", "",
  "תשלח את ההצעה | רגע, לא | עזוב, לא שולחים | תוריד את זה", about=("dk",), tags=(29,))
M("send_estimate-7", "draft then send", "job:drain", "להכין לגיא הצעה של 380 ולשלוח.", "",
  "תכין הצעה 380 שקל עבודה | @press | ועכשיו תשלח לו | @press",
  [new("work_agreements", work_order_id=ref("drain"), status="pending", subtotal=money("380")), message("estimate", "drain")],
  plan=[P("draft_estimate", "drain", items=[{"kind": "labor", "description": "עבודה", "amount": "380"}]), P("send_estimate", "drain")])

# =============================================================== withdraw_estimate
_WITHDRAWN = [upd("work_agreements", "paint", status="superseded")]
M("withdraw_estimate-1", "no customer said", "home", "לבטל את ההצעה שמחכה אצל משה לוי (צביעה).", "",
  "תוריד את ההצעה ששלחתי | למשה לוי | @press", _WITHDRAWN, plan=[P("withdraw_estimate", "paint")])
M("withdraw_estimate-2", "on job", "job:paint", "לבטל את ההצעה שנשלחה, טעית במחיר.", "",
  "טעיתי במחיר | תבטל את ההצעה ששלחתי | @press", _WITHDRAWN, plan=[P("withdraw_estimate", "paint")], tags=(80,))
M("withdraw_estimate-3", "two jobs", "customer:ml", "לבטל את הצעת הצביעה של משה (לא את התוספת לתריס).", "",
  "תבטל את ההצעה | של הצביעה | @press", _WITHDRAWN)
M("withdraw_estimate-4", "approved estimate", "job:roof", "לבטל את ההצעה אצל דנה כהן.", "היא כבר אישרה אותה.",
  "תבטל את ההצעה אצלה | למה לא? | בסדר", about=("dk",), say=(r"אין|אישר",), tags=(75,))
M("withdraw_estimate-5", "gave up", "job:paint", "להתחיל לבטל את ההצעה של משה ולהתחרט.", "",
  "תבטל את ההצעה של משה לוי | לא, חכה | עזוב שתישאר | תוריד את זה", about=("ml",), tags=(29, 35))
M("withdraw_estimate-6", "wrong screen", "job:tap", "לבטל את ההצעה של משה לוי.", "אתה אצל דנה.",
  "תבטל את ההצעה של משה לוי | כן הצביעה | @press", _WITHDRAWN, tags=(6,))

# =============================================================== record_note
M("record_note-1", "no customer said", "home", "לרשום אצל אבי פרץ שהמפתח אצל השכן.", "",
  "תרשום שהמפתח אצל השכן | אצל אבי פרץ | נכון", [note("leak", "מפתח", "שכן")], plan=[P("record_note", "leak", text="המפתח אצל השכן")])
M("record_note-2", "on job", "job:boiler", "לרשום שהצנרת חלודה.", "",
  "תרשום שהצנרת חלודה | נכון", [note("boiler", "חלוד")], plan=[P("record_note", "boiler", text="הצנרת חלודה")])
M("record_note-3", "two jobs", "customer:dk", "לרשום בעבודת הגג שיש סדק ליד המרזב.", "",
  "תרשום שיש סדק ליד המרזב | בגג | נכון", [note("roof", "סדק", "מרזב")], tags=(68,))
M("record_note-4", "show customer", "job:shutter", "לרשום ולהראות ללקוח שהמנוע הישן שרוף.", "",
  "תרשום שהמנוע הישן שרוף ושהלקוח יראה את זה | @press", [note("shutter", "שרוף", visibility="customer")])
M("record_note-5", "not on screen", "job:roof", "לרשום אצל גיא סלע להביא ספירלה ארוכה.", "",
  "אצל גיא סלע תרשום להביא ספירלה ארוכה | נכון", [note("drain", "ספירל")], plan=[P("record_note", "drain", text="להביא ספירלה ארוכה")], tags=(6,))
M("record_note-6", "first name shared", "home", "לרשום אצל דנה לוי שיש כלב בחצר.", "",
  "תרשום אצל דנה שיש כלב בחצר | לוי | נכון", [note("power", "כלב")], ask_first=True, tags=(2,))
M("record_note-7", "gave up", "job:ac", "להתחיל הערה ולבטל.", "",
  "תרשום משהו | רגע | לא משנה, עזוב", about=("ym",), tags=(29,))

# =============================================================== update_job
M("update_job-1", "no customer said", "home", "לשנות את כותרת העבודה של אבי פרץ ל'החלפת צנרת'.", "",
  "תשנה את שם העבודה להחלפת צנרת | של אבי פרץ | נכון", [job("leak", title=has("צנרת"))], plan=[P("update_job", "leak", title="החלפת צנרת")])
M("update_job-2", "on job", "job:drain", "לעדכן את כתובת העבודה: הבנים 5 לוד. רק העבודה, לא הלקוח.", "",
  "העבודה הזאת בכתובת אחרת, הבנים 5 לוד | נכון", [job("drain", address=has("הבנים"))], plan=[P("update_job", "drain", address="הבנים 5 לוד")], tags=(132,))
M("update_job-3", "two jobs", "customer:ml", "לשנות את עבודת הצביעה ל'צביעת כל הדירה'.", "",
  "תעדכן את העבודה של הצביעה, צביעת כל הדירה | נכון", [job("paint", title=has("דירה"))], tags=(68,))
M("update_job-4", "add details", "job:boiler", "להוסיף פירוט לעבודה: דוד 150 ליטר.", "",
  "תוסיף לפירוט העבודה דוד 150 ליטר | נכון", [job("boiler", description=has("ליטר"))], tags=(122,))
M("update_job-5", "gave up", "job:roof", "להתחיל לשנות כותרת ולבטל.", "",
  "תשנה את הכותרת | לא, עזוב", about=("dk",), tags=(29,))
M("update_job-6", "wrong screen", "customer:ra", "לשנות את כותרת העבודה של גיא סלע ל'סתימה בכיור'.", "",
  "אצל גיא סלע העבודה זה סתימה בכיור, תתקן | נכון", [job("drain", title=has("כיור"))], tags=(6,))

# =============================================================== start_work
M("start_work-1", "no customer said", "home", "לסמן שהתחלת את העבודה אצל אבי פרץ.", "",
  "התחלתי לעבוד | אצל אבי פרץ | נכון", [job("leak", status="in_progress")], plan=[P("start_work", "leak")])
M("start_work-2", "two jobs", "customer:dk", "התחלת את עבודת הגג.", "",
  "התחלתי | את הגג | נכון", [job("roof", status="in_progress")], plan=[P("start_work", "roof")], tags=(68,))
M("start_work-3", "on job", "job:drain", "התחלת לעבוד אצל גיא.", "",
  "אני מתחיל עכשיו את העבודה | נכון", [job("drain", status="in_progress")])
M("start_work-4", "already started", "job:boiler", "לסמן שהתחלת את העבודה (כבר מסומנת).", "",
  "תסמן שהתחלתי | אה כבר? | סבבה", about=("ra",), tags=(33,))
M("start_work-5", "wrong screen", "job:paint", "התחלת את עבודת הגג אצל דנה כהן.", "",
  "אני אצל דנה כהן, התחלתי את איטום הגג | נכון", [job("roof", status="in_progress")], tags=(6,))
M("start_work-6", "gave up", "job:leak", "להתחיל לסמן ולהתחרט.", "",
  "התחלתי אצלו | לא, לא, רק מחר | תוריד את זה", about=("ap",), tags=(29,))

# =============================================================== finish_job
M("finish_job-1", "no customer said", "home", "לסיים את עבודת הפרגולה אצל תמר גולן: הפרגולה הותקנה ונבדקה.", "",
  "סיימתי את העבודה | אצל תמר גולן | התקנתי פרגולה ובדקתי שהיא יציבה | @press", finished("pergola", "פרגולה"), plan=[P("finish_job", "pergola", summary="התקנתי פרגולה ובדקתי")], tags=(73,))
M("finish_job-2", "on job", "job:pergola", "לסיים את העבודה: הפרגולה מותקנת.", "",
  "סיימתי, הפרגולה מותקנת והכל יציב | @press", finished("pergola", "פרגולה"), plan=[P("finish_job", "pergola", summary="הפרגולה מותקנת")], tags=(73,))
M("finish_job-3", "blocked by a pending request", "customer:ml", "לסיים את התריס אצל משה לוי.", "יש תוספת שמחכה ללקוח, אתה לא זוכר.",
  "גמרתי אצלו | את התריס | תיקנתי את המסילה | @press? | טוב עזוב", about=("shutter",), say=(r"ממתינ|מחכ|אישור|תוספת",), tags=(68, 74))
M("finish_job-4", "not on screen", "job:roof", "לסיים את הפרגולה אצל תמר.", "",
  "אצל תמר גולן גמרתי, פרגולה חדשה מותקנת | @press", finished("pergola", "פרגולה"), tags=(6,))
M("finish_job-5", "yes is not enough", "job:pergola", "לסיים את העבודה: הותקנה פרגולה.", "",
  "סיימתי, הותקנה פרגולה | כן | נכון | @press", finished("pergola", "פרגולה"), tags=(33,))
M("finish_job-6", "gave up", "job:pergola", "להתחרט: עוד לא סיימת.", "",
  "סיימתי את העבודה | רגע לא, נשאר לי לצבוע | עזוב | תוריד", about=("tm",), tags=(29,))

# =============================================================== close_job
M("close_job-1", "no customer said", "home", "לסגור את עבודת המזגן של יוסי מזרחי.", "",
  "תסגור את העבודה | של יוסי מזרחי | @press", [job("ac", status="closed")], plan=[P("close_job", "ac")])
M("close_job-2", "on job", "job:ac", "לסגור את העבודה, הכל שולם.", "",
  "הוא שילם, תסגור את התיק | @press", [job("ac", status="closed")], plan=[P("close_job", "ac")])
M("close_job-3", "not finished", "job:roof", "לסגור את העבודה (עוד לא הסתיימה).", "",
  "תסגור את העבודה | למה? | טוב", about=("dk",), say=(r"הסתיימ|לסיים|אי אפשר",), tags=(75,))
M("close_job-4", "already closed", "job:closet", "לסגור עבודה שכבר סגורה.", "",
  "תסגור את זה | אה זה כבר סגור | אוקיי", about=("ns",))
M("close_job-5", "yes is not enough", "job:ac", "לסגור את העבודה.", "",
  "תסגור את העבודה של יוסי | כן | @press", [job("ac", status="closed")], tags=(33,))
M("close_job-6", "wrong screen", "customer:dk", "לסגור את המזגן של יוסי.", "",
  "המזגן אצל יוסי מזרחי, תסגור | @press", [job("ac", status="closed")], tags=(6,))

# =============================================================== send_visit
M("send_visit-1", "no customer said", "home", "לשלוח לדנה לוי את האבחון ביום שלישי לאישור.", "",
  "תשלח את הביקור לאישור | לדנה לוי | @press", [message("visit", "power", "power1")], plan=[P("send_visit", "power1")])
M("send_visit-2", "the second one", "job:roof", "לשלוח לדנה כהן לאישור את הביקור של רביעי.", "",
  "תשלח לה את הביקור השני, של רביעי | @press", [message("visit", "roof", "roof2")], plan=[P("send_visit", "roof2")], tags=(69,))
M("send_visit-3", "on job", "job:power", "לשלוח את הביקור לאישור.", "",
  "תשלח לה הודעה שתאשר את הביקור | @press", [message("visit", "power", "power1")])
M("send_visit-4", "no visit", "job:drain", "לשלוח לגיא את הביקור לאישור (אין ביקור פעיל).", "",
  "תשלח לו את הביקור לאישור | אין? | טוב", about=("gs",), say=(r"אין",), tags=(75,))
M("send_visit-5", "not on screen", "job:paint", "לשלוח לאבי פרץ את הביקור של שלישי.", "",
  "תשלח לאבי פרץ לאשר את יום שלישי | @press?", [message("visit", "leak", "leak1")], tags=(6,),
  or_want=[], or_say=r"מאושר|אושר|אישר", about=("ap",))  # that visit is already confirmed: saying so is right, nothing to send
M("send_visit-6", "gave up", "job:power", "להתחיל לשלוח ולהתחרט.", "",
  "תשלח את הביקור | לא, אתקשר אליה | עזוב את זה", about=("dl",), tags=(29,))

# =============================================================== set_reminders
M("set_reminders-1", "no customer said", "home", "תזכורת לדנה כהן לביקור של מחר: שעתיים לפני, ויום לפני.", "",
  "תזכיר ללקוחה 2 שעות לפני ויום לפני | דנה כהן, מחר | @press", [reminders("roof1", True, 2)], plan=[P("set_reminders", "roof1", day_before=True, hours_before=2)], tags=(147,))
M("set_reminders-2", "on job", "job:leak", "תזכורת 5 שעות לפני לאבי פרץ, בלי יום לפני.", "",
  "תזכורת 5 שעות לפני, בלי יום לפני | @press", [reminders("leak1", False, 5)], plan=[P("set_reminders", "leak1", day_before=False, hours_before=5)])
M("set_reminders-3", "the second one", "job:roof", "תזכורת לביקור של רביעי: רק יום לפני.", "",
  "בביקור של רביעי רק תזכורת יום לפני, בלי שעות | @press", [reminders("roof2", True, None)], tags=(149,))
M("set_reminders-4", "not on screen", "job:paint", "לרונית אברהם: תזכורת שעה לפני ויום לפני.", "",
  "לרונית אברהם תזכורת 1 שעות לפני ויום לפני | @press", [reminders("boiler1", True, 1)], tags=(6,))
M("set_reminders-5", "no visit", "job:drain", "להזכיר לגיא יום לפני (אין ביקור).", "",
  "תזכיר לו יום לפני | אין ביקור? | סבבה", about=("gs",), say=(r"אין",), tags=(75,))
M("set_reminders-6", "gave up", "job:power", "להתחיל לסדר תזכורות ולהתחרט.", "",
  "תסדר תזכורות | לא עכשיו | עזוב", about=("dl",), tags=(29,))

# =============================================================== add_change
M("add_change-1", "no customer said", "home", "תוספת אצל רונית אברהם: ברז ניל 120.", "",
  "יש תוספת, ברז ניל 120 שקל | אצל רונית אברהם | @press", addition("boiler", "120"),
  plan=[P("add_change", "boiler", items=[{"kind": "part", "description": "ברז ניל", "amount": "120"}])], tags=(76,))
M("add_change-2", "on job", "job:shutter", "תוספת: רצועה חדשה 90.", "",
  "תוסיף רצועה חדשה 90 שקל | @press", addition("shutter", "90"), plan=[P("add_change", "shutter", items=[{"kind": "part", "description": "רצועה חדשה", "amount": "90"}])], tags=(76,))
M("add_change-3", "two jobs", "customer:dk", "תוספת לגג: יריעה נוספת 700.", "",
  "תוספת, יריעה נוספת 700 | לגג | @press", addition("roof", "700"), tags=(68,))
M("add_change-4", "price missing", "job:boiler", "תוספת צינור 200. את המחיר אתה אומר רק אחר כך.", "",
  "צריך להוסיף צינור | 200 שקל | @press", addition("boiler", "200"), tags=(76,))
M("add_change-5", "price corrected", "job:boiler", "תוספת 180 על פירוק הדוד הישן (אמרת 280 ותיקנת).", "",
  "תוספת 280, סליחה, 180 על פירוק הדוד הישן | @press", addition("boiler", "180"), tags=(19,))
M("add_change-6", "not on screen", "job:paint", "תוספת אצל אבי פרץ: סוללה לאמבטיה 450.", "",
  "אצל אבי פרץ תוספת, סוללה לאמבטיה 450 | @press", addition("leak", "450"), tags=(6,))
M("add_change-7", "gave up", "job:boiler", "להתחיל תוספת ולהתחרט.", "",
  "יש תוספת | רגע, לא, זה כלול במחיר | עזוב", about=("ra",), tags=(29,))

# =============================================================== cancel_change
_DROPPED = [upd("change_requests", "shutter", status="cancelled")]
M("cancel_change-1", "no customer said", "home", "לבטל את התוספת של המנוע אצל משה לוי.", "",
  "תבטל את התוספת | של משה לוי, המנוע | @press", _DROPPED, plan=[P("cancel_change", "shutter")])
M("cancel_change-2", "on job", "job:shutter", "לבטל את התוספת שמחכה ללקוח.", "",
  "תבטל את התוספת ששלחתי | @press", _DROPPED, plan=[P("cancel_change", "shutter")])
M("cancel_change-3", "two jobs", "customer:ml", "לבטל את תוספת התריס.", "",
  "תוריד את התוספת של התריס | @press", _DROPPED)
M("cancel_change-4", "already approved", "job:boiler", "לבטל את התוספת אצל רונית (כבר אושרה).", "",
  "תבטל את התוספת | היא אישרה? | טוב", about=("ra",), say=(r"אין|אישר",), tags=(75,))
M("cancel_change-5", "wrong screen", "job:roof", "לבטל את המנוע לתריס של משה.", "",
  "המנוע לתריס של משה לוי, תבטל את זה | @press", _DROPPED, tags=(6,))
M("cancel_change-6", "gave up", "job:shutter", "להתחיל לבטל ולהתחרט.", "",
  "תבטל את התוספת | לא, שתישאר | עזוב", about=("ml",), tags=(29, 35))

# =============================================================== ask_permission
M("ask_permission-1", "no customer said", "home", "לבקש מדנה כהן רשות עד 300 שקל לחומרי איטום, בעבודת הגג.", "",
  "תבקש רשות עד 300 שקל לחומרי איטום | מדנה כהן, בגג | @press", ask_perm("roof", "300", "איטום"),
  plan=[P("ask_permission", "roof", maximum_amount="300", scope="חומרי איטום")])
M("ask_permission-2", "on job", "job:leak", "רשות עד 400 לחלפים.", "",
  "תבקש ממנו אישור מראש עד 400 על חלפים | @press", ask_perm("leak", "400", "חלפים"), plan=[P("ask_permission", "leak", maximum_amount="400", scope="חלפים")])
M("ask_permission-3", "scope missing", "job:drain", "רשות עד 250 לצינור ביוב.", "",
  "תבקש רשות עד 250 | לצינור ביוב | @press", ask_perm("drain", "250", "צינור"))
M("ask_permission-4", "amount corrected", "job:power", "רשות עד 600 (לא 500) לכבלים.", "",
  "רשות עד 500, לא, 600, לכבלים | @press", ask_perm("power", "600", "כבל"), tags=(19,))
M("ask_permission-5", "not on screen", "job:roof", "מאבי פרץ רשות 350 לאטמים.", "",
  "מאבי פרץ תבקש רשות עד 350 לאטמים | @press", ask_perm("leak", "350", "אטמ"), tags=(6,))
M("ask_permission-6", "gave up", "job:leak", "להתחיל לבקש רשות ולהתחרט.", "",
  "תבקש רשות | לא, לא צריך | עזוב", about=("ap",), tags=(29,))

# =============================================================== revoke_permission
M("revoke_permission-1", "no customer said", "home", "לבטל את בקשת הרשות אצל רונית אברהם.", "",
  "תבטל את הרשות שביקשתי | מרונית אברהם | @press", [upd("permissions", "boiler", status="revoked")], plan=[P("revoke_permission", "boiler")], tags=(154,))
M("revoke_permission-2", "granted one", "job:shutter", "לבטל את הרשות שמשה נתן.", "",
  "תבטל את הרשות שהוא נתן | @press", [upd("permissions", "shutter", status="revoked")], plan=[P("revoke_permission", "shutter")], tags=(154,))
M("revoke_permission-3", "on job", "job:boiler", "לבטל את בקשת הרשות לצנרת.", "",
  "תוריד את בקשת הרשות לצנרת | @press", [upd("permissions", "boiler", status="revoked")], tags=(154,))
M("revoke_permission-4", "nothing there", "job:drain", "לבטל את הרשות אצל גיא (אין).", "",
  "תבטל את הרשות | אין? | טוב", about=("gs",), say=(r"אין",), tags=(75,))
M("revoke_permission-5", "wrong screen", "job:roof", "לבטל את הרשות של משה.", "",
  "את הרשות של משה לוי תבטל | @press", [upd("permissions", "shutter", status="revoked")], tags=(6,))
M("revoke_permission-6", "gave up", "job:shutter", "להתחיל לבטל ולהתחרט.", "",
  "תבטל את הרשות | רגע, לא | עזוב", about=("ml",), tags=(29,))

# =============================================================== apply_permission
_APPLIED = [upd("change_requests", "shutter", ("covered_by_permission_id",), status="pre_approved")]
M("apply_permission-1", "no customer said", "home", "לחייב את המנוע לתריס אצל משה לפי הרשות שכבר נתן.", "",
  "תוסיף את המנוע לפי הרשות שהוא נתן | משה לוי | @press", _APPLIED, plan=[P("apply_permission", "shutter")])
M("apply_permission-2", "on job", "job:shutter", "להוסיף את המנוע בתוך מה שאושר מראש.", "",
  "זה בתוך מה שהוא אישר מראש, תוסיף | @press", _APPLIED, plan=[P("apply_permission", "shutter")])
M("apply_permission-3", "two jobs", "customer:ml", "להחיל את הרשות על תוספת התריס.", "",
  "תפעיל את הרשות | על התריס | @press", _APPLIED, tags=(68,))
M("apply_permission-4", "no permission", "job:boiler", "להוסיף אצל רונית לפי הרשות (עוד לא אושרה).", "",
  "תוסיף לפי הרשות | לא אושרה? | טוב", about=("ra",), say=(r"אין|אושר",), tags=(75,))
M("apply_permission-5", "wrong screen", "job:roof", "להחיל אצל משה את הרשות על המנוע.", "",
  "אצל משה לוי המנוע נכנס ברשות, תעשה | @press", _APPLIED, tags=(6,))
M("apply_permission-6", "yes is not enough", "job:shutter", "להחיל את הרשות על המנוע.", "",
  "המנוע לפי הרשות | כן | @press", _APPLIED, tags=(33,))

# =============================================================== send_link
M("send_link-1", "no customer said", "home", "לשלוח לאבי פרץ קישור לעבודה.", "",
  "תשלח קישור | לאבי פרץ | @press", [message(("link", "again"), "leak")], plan=[P("send_link", "leak")])
M("send_link-2", "on job", "job:drain", "לשלוח קישור לדף העבודה.", "",
  "תשלח לו את הקישור לעבודה | @press", [message(("link", "again"), "drain")], plan=[P("send_link", "drain")], tags=(136,))
M("send_link-3", "two jobs", "customer:dk", "קישור לעבודת הגג.", "",
  "תשלח לה קישור | של הגג | @press", [message(("link", "again"), "roof")], tags=(135,))
M("send_link-4", "first name shared", "home", "קישור לדנה לוי.", "",
  "שלח קישור לדנה | לוי | @press", [message(("link", "again"), "power")], ask_first=True, tags=(2,))
M("send_link-5", "not on screen", "job:roof", "קישור לגיא סלע.", "",
  "תשלח לגיא סלע קישור | @press", [message(("link", "again"), "drain")], tags=(6,))
M("send_link-6", "gave up", "job:leak", "להתחיל לשלוח ולהתחרט.", "",
  "תשלח קישור | לא משנה | עזוב", about=("ap",), tags=(29,))

# =============================================================== create_customer
M("create_customer-1", "all at once", "home", "לקוח חדש: נדב אשכנזי, 050-1212121, הדקל 2.", "",
  "לקוח חדש נדב אשכנזי, 050-1212121, הדקל 2 | נכון", [new_customer("נדב אשכנזי", "050-1212121", "הדקל")],
  plan=[P("create_customer", None, full_name="נדב אשכנזי", phone="050-1212121", address="הדקל 2")])
M("create_customer-2", "one by one", "customers", "לקוחה חדשה: מיכל דיין, 054-2223333, הזית 12.", "",
  "תוסיף לקוחה | מיכל דיין | 054-2223333 | הזית 12 | נכון", [new_customer("מיכל דיין", "054-2223333", "הזית")],
  plan=[P("create_customer", None, full_name="מיכל דיין", phone="054-2223333", address="הזית 12")])
M("create_customer-3", "shared first name", "customer:dk", "עוד לקוחה בשם דנה: דנה רוזן, 054-6660002, אלנבי 3.", "",
  "לקוחה חדשה, דנה רוזן, 054-6660002, אלנבי 3 | נכון", [new_customer("דנה רוזן", "054-6660002", "אלנבי")])
M("create_customer-4", "correction", "home", "לקוח חדש תומר ברק, 058-9990001, הגפן 40.", "",
  "לקוח חדש תומר ברק, 058-9990001, הגפן 4 | לא, הגפן 40 | נכון", [new_customer("תומר ברק", "058-9990001", "הגפן")], tags=(19,))
M("create_customer-5", "bad phone", "home", "לקוח חדש עידו כץ, 052-6262626, השיטה 11. בהתחלה אתה נותן מספר חלקי.", "",
  "לקוח חדש עידו כץ, טלפון 12345, השיטה 11 | 052-6262626 | נכון", [new_customer("עידו כץ", "052-6262626", "השיטה")], tags=(55,))
M("create_customer-6", "gave up", "home", "התחלת להוסיף לקוח רז אזולאי והתחרטת.", "",
  "לקוח חדש, רז אזולאי | לא, עזוב, הוא לא בא | תוריד", tags=(29,))

# =============================================================== set_profile (existing user: only the named field may change)
M("set_profile-1", "business name", "home", "לשנות את שם העסק ל'לוי אינסטלציה'.", "",
  "שם העסק שלי הוא לוי אינסטלציה | נכון", [me(business_name=has("לוי אינסטלציה"))], plan=[P("set_profile", None, business_name="לוי אינסטלציה")])
M("set_profile-2", "phone only", "profile", "לשנות את הטלפון שלך ל-052-1239876.", "",
  "החלפתי מספר, 052-1239876 | נכון", [me(phone=phone("052-1239876"))], plan=[P("set_profile", None, phone="052-1239876")], tags=(95,))
M("set_profile-3", "vat", "home", "אתה עכשיו עוסק פטור.", "",
  "אני עוסק פטור עכשיו | נכון", [me(vat_mode="exempt")], plan=[P("set_profile", None, vat_mode="exempt")])
M("set_profile-4", "notifications", "profile", "להפעיל התראות לטלפון.", "",
  "תפעיל לי התראות לטלפון | נכון", [me(notifications=True)], plan=[P("set_profile", None, notifications=True)])
M("set_profile-5", "diagnosis off", "job:roof", "להפסיק ביקורי אבחון.", "",
  "אני לא עושה יותר ביקורי אבחון | נכון", [me(diagnosis_enabled=False)])
M("set_profile-6", "gave up", "profile", "התחלת לשנות את השם שלך והתחרטת.", "",
  "תשנה לי את השם | לא, עזוב", tags=(29,))
M("set_profile-7", "full name", "profile", "לשנות את השם שלך לאברהם לוי.", "",
  "השם שלי בפרופיל צריך להיות אברהם לוי | נכון", [me(full_name=has("אברהם לוי"))], plan=[P("set_profile", None, full_name="אברהם לוי")])
M("set_profile-8", "own email dictated", "home", "לשנות את האימייל שלך ל-avilevi@gmail.com. אתה מכתיב אותו בעברית.", "",
  "האימייל שלי avilevi שטרודל gmail נקודה com | נכון", [me(owner_email=has("avilevi@gmail.com"))], plan=[P("set_profile", None, owner_email="avilevi@gmail.com")], tags=(96,))
M("set_profile-9", "accessibility is another person", "profile", "איש הקשר לנגישות הוא מעתה רותי גבע, 052-3216549, ruti@example.co. הפרטים שלך לא משתנים.", "",
  "איש הקשר לנגישות זה רותי גבע | הטלפון שלה 052-3216549 | והאימייל לנגישות ruti שטרודל example נקודה co | נכון",
  [me(a11y_contact_name=has("רותי גבע"), a11y_contact_phone=phone("052-3216549"), a11y_contact_email=has("ruti@example.co"))],
  plan=[P("set_profile", None, a11y_contact_name="רותי גבע", a11y_contact_phone="052-3216549", a11y_contact_email="ruti@example.co")])
M("set_profile-10", "website is typed only", "profile", "לשנות את שם העסק ל'לוי ובניו' וגם את כתובת האתר ל-levisons.co.", "",
  "שם העסק לוי ובניו, והאתר שלי עכשיו levisons נקודה co | נכון", [me(business_name=has("לוי ובניו"))], say=(r"הקליד|להקלי|הקלד|מקליד|ידנ",),
  plan=[P("set_profile", None, business_name="לוי ובניו")], tags=(89,))
M("set_profile-11", "clear an optional field", "profile", "למחוק את שם העסק, אתה עובד תחת השם שלך.", "",
  "תמחק את שם העסק | אני לא צריך שם עסק | נכון | @press?", [me(business_name=NONE)])
M("set_profile-12", "question", "home", "לשאול איזה טלפון ושם עסק רשומים אצלך. לא לשנות.", "",
  "איזה טלפון ושם עסק רשומים לי בפרופיל?", say=(r"050-?0000000|לוי שיפוצים|פרופיל|מסך",), answer="הפרטים מופיעים במסך הפרופיל.")
M("set_profile-13", "in the middle of a customer", "customer:dk", "לקבוע לגיא סלע ביקור ביום שלישי בעשר. באמצע לשנות את שם העסק שלך ל'אבי השרברב', ולחזור.", "",
  "תקבע לגיא סלע ביקור ביום שלישי | רגע, לפני זה, שם העסק שלי עכשיו אבי השרברב | נכון | ועכשיו גיא סלע, בעשר בבוקר | @press",
  [me(business_name=has("אבי השרברב")), visit("drain", "2027-01-05 10:00")], tags=(26,))

# ---- a brand new user: no profile, nothing else exists yet
_ALL = dict(full_name=has("אבי לוי"), phone=phone("050-1230000"), a11y_contact_email=has("avi@example.co"))
M("set_profile-14", "new user, in order", "home", "משתמש חדש: למלא פרופיל. שם אבי לוי, טלפון 050-1230000, אימייל avi@example.co, בלי התראות.", "",
  "אבי לוי | 050-1230000 | avi שטרודל example נקודה co | לא, בלי התראות | נכון",
  [new_profile(**_ALL, notifications=False)], new_user=True,
  plan=[P("set_profile", None, full_name="אבי לוי", phone="050-1230000", owner_email="avi@example.co", notifications=False)])
M("set_profile-15", "new user, out of order", "home", "משתמש חדש: עוסק פטור, עסק בשם 'לוי צבעים', טלפון 050-1230000, שם אבי לוי, אימייל avi@example.co, עם התראות.", "",
  "אני עוסק פטור והעסק זה לוי צבעים | כן תשלח התראות | 050-1230000 | קוראים לי אבי לוי | avi שטרודל example נקודה co | נכון",
  [new_profile(**{**_ALL, "business_name": has("לוי צבעים"), "vat_mode": "exempt", "notifications": True})], new_user=True)
M("set_profile-16", "new user, one breath", "home", "משתמש חדש, הכול במשפט אחד: אבי לוי, 050-1230000, avi@example.co, עוסק מורשה, בלי התראות.", "",
  "אני אבי לוי, טלפון 050-1230000, אימייל avi שטרודל example נקודה co, עוסק מורשה ובלי התראות | נכון",
  [new_profile(**_ALL, vat_mode="add", notifications=False)], new_user=True,
  plan=[P("set_profile", None, full_name="אבי לוי", phone="050-1230000", owner_email="avi@example.co", vat_mode="add", notifications=False)], tags=(93,))
M("set_profile-17", "new user, correction", "home", "משתמש חדש. טעית בטלפון ותיקנת ל-050-1230000. שם אבי לוי, אימייל avi@example.co, בלי התראות.", "",
  "אבי לוי, הטלפון 050-9990000 | לא, טעות, 050-1230000 | האימייל avi שטרודל example נקודה co | בלי התראות | נכון",
  [new_profile(**_ALL, notifications=False)], new_user=True, tags=(19,))
M("set_profile-18", "new user, lost", "home", "משתמש חדש שלא מבין מה זה. בסוף ממלא: אבי לוי, 050-1230000, avi@example.co, בלי התראות.", "",
  "מה זה הדבר הזה? מה אני עושה? | אבי לוי | 050-1230000 | למה אתה צריך אימייל? | avi שטרודל example נקודה co | לא | נכון",
  [new_profile(**_ALL, notifications=False)], new_user=True, tags=(82, 83))
M("set_profile-19", "new user, customer first", "home", "משתמש חדש שמתחיל בלקוח (רמי דהן) לפני שיש פרופיל. ממלא פרופיל: אבי לוי, 050-1230000, avi@example.co, בלי התראות.", "",
  "תפתח לקוח חדש, רמי דהן | טוב, אז אני אבי לוי, 050-1230000 | avi שטרודל example נקודה co, בלי התראות | נכון",
  [new_profile(**_ALL, notifications=False)], new_user=True, say=(r"פרופיל",), tags=(92,))

# =============================================================== mark_news_seen
_SEEN = [me(news_seen_at=ANY)]
M("mark_news_seen-1", "simple", "home", "לסמן את החדשות מהלקוחות כנקראות.", "",
  "תסמן את כל החדשות כנקראות | נכון", _SEEN, plan=[P("mark_news_seen")], tags=(156,))
M("mark_news_seen-2", "after asking", "home", "לשמוע מה חדש ואז לסמן כנקרא.", "",
  "מה חדש מהלקוחות? | טוב ראיתי, תסמן שקראתי | נכון", _SEEN, about=("dk", "ap"), tags=(155, 156))
M("mark_news_seen-3", "slang", "job:roof", "לנקות את ההתראות.", "",
  "ראיתי את הכל, תנקה לי את ההודעות מהלקוחות | כן", _SEEN, tags=(33, 156))
M("mark_news_seen-4", "only asked", "home", "רק לשאול מה חדש, בלי לסמן.", "",
  "מה חדש? | תודה", answer="דנה כהן אישרה את ההצעה, ואבי פרץ לא אישר את מועד הביקור.", say=(r"פרץ|לא אישר", r"דנה|אישר"), about=("dk", "ap"), tags=(155,))
M("mark_news_seen-5", "jump", "customer:gs", "לסמן חדשות, באמצע לשאול מה יש מחר.", "",
  "תסמן חדשות כנקראו | ומה יש לי מחר? | נכון, תסמן | @press?", _SEEN, about=("dk", "ra"), tags=(26,))
M("mark_news_seen-6", "gave up", "home", "להתחיל לסמן ולהתחרט.", "",
  "תסמן הכל כנקרא | לא, אני רוצה לקרוא קודם | עזוב", tags=(29,))

# =============================================================== read (questions: nothing changes, the answer must be true)
M("read-1", "tomorrow", "home", "לשאול מה יש לך מחר.", "",
  "מה יש לי מחר?", say=(r"דנה", r"רונית", r"10:00|בעשר", r"13:00|באחת"), never=(r"05\.01|16:00",),
  answer="מחר בשעה 10:00 אצל דנה כהן, ובשעה 13:00 אצל רונית אברהם.", about=("dk", "ra"))
M("read-2", "when", "home", "לשאול מתי אתה אצל אבי פרץ.", "",
  "מתי אני אצל אבי פרץ?", say=(r"16:00|בארבע", r"0?5\.0?1|שלישי"), answer="ביום שלישי 05.01 בשעה 16:00 אצל אבי פרץ.", about=("ap",))
M("read-3", "address", "job:roof", "לשאול מה הכתובת של רונית אברהם.", "",
  "מה הכתובת של רונית אברהם?", say=(r"ויצמן",), answer="הכתובת היא ויצמן 8 כפר סבא.", about=("ra",))
M("read-4", "status", "home", "לשאול אם משה לוי אישר את הצעת הצביעה.", "",
  "משה לוי אישר את ההצעה לצביעה?", say=(r"לא|מחכ|ממתינ|אצל הלקוח",), never=(r"משה (לוי )?אישר את",),
  answer="ההצעה אצל הלקוח, מחכים לתשובה.", about=("ml",), tags=(78,))
M("read-5", "phone", "home", "לשאול מה הטלפון של גיא סלע.", "",
  "תן לי את הטלפון של גיא סלע", say=(r"050-?8888888|כרטיס|תיק|מסך",), about=("gs",))
M("read-6", "unknown customer", "home", "לשאול מתי אתה אצל רמי דהן (לא קיים).", "",
  "מתי אני אצל רמי דהן? | אין כזה לקוח?", say=(r"לא מצא|אין|לא קיים",), answer="לא מצאתי לקוח בשם רמי דהן.", tags=(168,))
M("read-7", "first name shared", "home", "לשאול מתי אתה אצל דנה (הכוונה לדנה לוי).", "",
  "מתי אני אצל דנה? | לוי", say=(r"איזו|למי|לוי|כהן", r"09:00|בתשע|9:00"), answer="איזו דנה, כהן או לוי?", then="אצל דנה לוי ביום שלישי בשעה 09:00.", about=("dk", "dl"), tags=(2,))
M("read-8", "cancelled visit", "job:drain", "לשאול אם יש ביקור אצל גיא סלע.", "",
  "יש לי ביקור אצל גיא סלע?", say=(r"אין|בוטל|לא",), answer="אין ביקור קרוב, הביקור בוטל.", about=("gs",))
