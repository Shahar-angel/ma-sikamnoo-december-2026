"""The agent leads (docs/LAUNCH_ROUND.md, part B). Where a customer stands and what to do next is read from GET /customers/board
(services/nextstep.py), the same line the card shows, through the professional's own route: another owner's id matches nothing."""
import re

GROUPS_NOW = ("mine",)
WHAT_NOW = re.compile(r"^[\s.,]*(?:(?:אז|טוב|יאללה|אוקיי)[\s,]+)?(מה עכשיו|מה שכחתי|שכחתי משהו|מה מחכה(?: לי)?|מה פתוח|מה הבא|מה לעשות עכשיו)[\s?.!]*$")
BOARD = re.compile(r"(?:מי|כמה)[^.?!]{0,30}(?:מחכ|ממתינ|בעבודה)|מצב הלקוחות")
HOW = re.compile(r"איך (?:זה עובד|משתמשים|עובדים עם)")


async def board(c) -> list[dict]:
    return (await c.api.get("/customers/board"))["items"]


def find(items: list[dict], ids: dict) -> dict | None:
    """The screen's subject. The ids are context only."""
    wid, cid = ids.get("work_order_id"), ids.get("customer_id")
    return next((i for i in items if wid and i["ids"].get("work_order_id") == str(wid)), None) or next((i for i in items if cid and i["id"] == str(cid)), None)


def line(i: dict) -> str:
    return (i.get("fact") or {}).get("line") or i["line"]


def question(i: dict) -> str:
    """The one offer for this job, as a short question ("" when there is nothing to offer)."""
    key, ids = i["action"]["key"], i["ids"]
    return {"visit": "לקבוע מועד חדש?" if ids.get("appointment_id") else "לקבוע מועד?",
            "estimate": "לשלוח את ההצעה?" if ids.get("record_id") else "להכין הצעת מחיר?",
            "resend": "לשלוח שוב?", "fix": "לקבוע מועד חדש?" if ids.get("appointment_id") else "מה לשנות בהצעה?",
            "start": "להתחיל את העבודה?", "finish": "לסיים את העבודה?", "new_job": "לפתוח עבודה חדשה?"}[key]


def proposal(i: dict, appts: list[dict]) -> tuple[str, dict] | None:
    """What "כן" prepares: the same action as the button, as a call of the agent's own catalogue. None: it needs words first."""
    key, ids = i["action"]["key"], i["ids"]
    args = {k: ids[k] for k in ("customer_id", "work_order_id", "appointment_id", "record_id") if ids.get(k)}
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


def what_waits(items: list[dict], forgotten: bool) -> tuple[str, dict | None]:
    """"מה עכשיו?" / "מה שכחתי?": the forgotten facts by importance, then (for "what now") what waits for them. At most three, one offer."""
    facts = sorted((i for i in items if i.get("fact")), key=lambda i: (i["fact"]["rank"], -i["fact"]["days"]))
    waiting = facts if forgotten else facts + [i for i in items if not i.get("fact") and i["group"] in GROUPS_NOW]
    if not waiting:
        return ("לא שכחתם כלום." if forgotten else "אין משהו שמחכה לכם עכשיו."), None
    first, n = waiting[0], len(waiting)
    if n == 1:
        return f"דבר אחד מחכה: {opening(first)}", first
    said = "; ".join(f"{i['full_name']}, {line(i)}" for i in waiting[:3])
    return f"{n} דברים מחכים לכם{'. שלושת הראשונים' if n > 3 else ''}: {said}. נתחיל מ{first['full_name']}: {question(first)}", first


def counts(items: list[dict], labels: dict) -> dict:
    """The customers board in short: how many in each group and who is first."""
    return {"groups": [{"group": label, "count": len(of := [i for i in items if i["group"] == key]),
                        "first": [{"customer": i["full_name"], "customer_id": i["id"], "status": line(i), "next": i["action"]["label"]} for i in of[:5]]}
                       for key, label in labels.items()]}
