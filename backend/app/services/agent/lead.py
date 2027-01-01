"""The agent leads (docs/LAUNCH_ROUND.md, part B). Where a customer stands and what to do next is read from GET /customers/board
(services/nextstep.py), the same line the card shows, through the professional's own route: another owner's id matches nothing."""
import re

WHAT_NOW = re.compile(r"^[\s.,]*(?:(?:אז|טוב|יאללה|אוקיי|רגע|נו|סיימתי|גמרתי)(?:\s+(?:פה|כאן))?[\s,.]+)*(תסדר לי את היום|מה עושים(?: עכשיו)?|מה עכשיו|ו?עכשיו מה|מה קודם|מה עוד (?:צריך )?לעשות(?: כאן| פה)?|מה יש לי על הראש|מה שכחתי|שכחתי משהו|מה מחכה(?: לי)?|מה פתוח|מה הבא|מה לעשות(?: עכשיו)?|מה (?:אני )?צריך לעשות(?: עכשיו| היום)?|מה הצעד הבא|מאיפה (?:מתחילים|להתחיל)|מה (?:הכי )?דחוף)[\s?.!]*$")
MISSING = re.compile(r"^[\s.,]*(?:(?:אז|טוב)[\s,]+)?(מה חסר|מה עוד חסר|חסר משהו|מה עוד צריך(?: להשלים)?)(?: פה| כאן| בעבודה הזאת)?[\s?.!]*$")
FREE = re.compile(r"בלי תשלום|ללא תשלום|ללא עלות|בלי עלות|חינם|לא עולה|לא גובה")
GREETING = re.compile(r"^[\s.,!]*(?:(?:(?:בוקר|ערב) טוב|צהריים טובים|שלום|היי|הי|אהלן|מה נשמע|מה קורה|אחי)[\s,.!?]*)+$")
NO_VISIT = re.compile(r"^[\s.,!]*(?:לא[\s,.]+)?(?:בלי|אין צורך ב|לא צריך|לא רוצה) ?(?:ביקור|אבחון)[\s.,!?]*$")
CALL = re.compile(r"(?<![א-ת])(?:תתקשר|תתקשרי|תצלצל|תצלצלי)(?![א-ת])")
DECLINE = re.compile(r"^[\s.,!]*(?:בלי תשלום|ללא תשלום|ללא עלות|בלי עלות|חינם|זה חינם|לא עולה כלום|לא|אין לי (?:כתובת|אימייל|מייל)|אין לי|אין|אחר כך|אחר-כך|לא יודע(?:ת)?|לא עכשיו|דלג|תדלג|לא צריך|אין צורך|עזוב|עזבי|בהמשך|בלי)(?:[\s,]+(?:עכשיו|כרגע|את זה|תודה|אחר כך|בינתיים))*[\s.,!?]*$")
BOARD = re.compile(r"(?:מי|כמה)[^.?!]{0,30}(?:מחכ|ממתינ|בעבודה)|מצב הלקוחות")
HOW = re.compile(r"איך (?:זה עובד|משתמשים|עובדים עם)")


def short(text: str, limit: int = 40) -> str:
    """A stored name or title inside the agent's own sentence: trimmed, one line."""
    return " ".join(str(text).split())[:limit].rstrip()


async def board(c) -> list[dict]:
    return [{**i, "full_name": short(i["full_name"])} for i in (await c.api.get("/customers/board"))["items"]]


def find(items: list[dict], ids: dict) -> dict | None:
    """The screen's subject. The ids are context only."""
    wid, cid = ids.get("work_order_id"), ids.get("customer_id")
    return next((i for i in items if wid and i["ids"].get("work_order_id") == str(wid)), None) or next((i for i in items if cid and i["id"] == str(cid)), None)


def line(i: dict) -> str:
    return (i.get("fact") or {}).get("line") or (f"{i['line']}, ועוד לא נסגרה" if _done_open(i) else i["line"])


def _done_open(i: dict) -> bool:
    return i["action"]["key"] == "new_job" and bool(i["ids"].get("work_order_id"))


def question(i: dict) -> str:
    """The one offer for this job, as a short question ("" when there is nothing to offer)."""
    key, ids = i["action"]["key"], i["ids"]
    if _done_open(i):
        return "לסגור את העבודה?"
    return {"visit": "לקבוע מועד חדש?" if ids.get("appointment_id") else "לקבוע מועד?",
            "estimate": "לשלוח את ההצעה?" if ids.get("record_id") else "להכין הצעת מחיר?",
            "resend": "לשלוח שוב?", "fix": "לקבוע מועד חדש?" if ids.get("appointment_id") else "מה לשנות בהצעה?",
            "start": "להתחיל את העבודה?", "finish": "לסיים את העבודה?", "new_job": "לפתוח עבודה חדשה?"}[key]


def proposal(i: dict, appts: list[dict]) -> tuple[str, dict] | None:
    """What "כן" prepares: the same action as the button, as a call of the agent's own catalogue. None: it needs words first."""
    key, ids = i["action"]["key"], i["ids"]
    args = {k: ids[k] for k in ("customer_id", "work_order_id", "appointment_id", "record_id") if ids.get(k)}
    if _done_open(i):
        return "close_job", args
    if key == "visit":
        a = next((a for a in appts if a["id"] == ids.get("appointment_id")), None)
        return ("move_visit", args) if a and a["status"] in ("proposed", "change_requested") else ("schedule_visit", {**args, "appointment_id": None})
    if key == "fix":
        return ("schedule_visit", {**args, "appointment_id": None}) if ids.get("appointment_id") else None
    if key == "estimate":
        return ("send_estimate" if ids.get("record_id") else "draft_estimate"), args
    return {"resend": "send_again", "start": "start_work", "finish": "finish_job", "new_job": "open_job"}[key], args


def opening(i: dict) -> str:
    return f"{i['full_name']}, {line(i)}. {question(i)}"


def after_save(i: dict) -> str:
    """After a save: what is still missing for this job, once."""
    if i["group"] == "customer" and not i.get("fact"):
        return "מחכים לתשובת הלקוח."
    return "" if i["group"] == "done" else f"{line(i)}. {question(i)}"


def counts(items: list[dict], labels: dict) -> dict:
    """The customers board in short: how many in each group and who is first."""
    return {"groups": [{"group": label, "count": len(of := [i for i in items if i["group"] == key]),
                        "first": [{"customer": i["full_name"], "customer_id": i["id"], "status": line(i), "next": i["action"]["label"]} for i in of[:5]]}
                       for key, label in labels.items()]}
