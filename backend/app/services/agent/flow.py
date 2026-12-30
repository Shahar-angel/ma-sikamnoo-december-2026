"""The stage of a job, as frontend/js/stage.js flowOf decides it. Both are tested against the same cases (frontend/tests/fixtures/stage_cases.json):
change one and the fixture test of the other fails."""
from datetime import datetime, timezone

NAMES = {"inquiry": "פנייה", "diagnosis": "אבחון", "estimate": "הצעה", "work": "עבודה", "done": "סיום"}


def _at(s) -> datetime:
    return datetime.fromisoformat(str(s).replace("Z", "+00:00")) if s else datetime.fromtimestamp(0, timezone.utc)


def latest_estimate(ags: list[dict]) -> dict | None:
    approved = next((a for a in ags if a["status"] == "approved"), None)
    live = sorted((a for a in ags if a["status"] not in ("superseded", "cancelled")), key=lambda a: _at(a.get("created_at")), reverse=True)
    return approved or (live[0] if live else None)


def flow_of(status: str, appts: list[dict], agreements: list[dict], diag: bool, now: datetime) -> dict:
    live = [a for a in appts if a["status"] not in ("cancelled", "declined")]
    d = sorted((a for a in live if a["kind"] == "diagnosis"), key=lambda a: _at(a["starts_at"]))
    ag = latest_estimate(agreements)
    st = ag["status"] if ag else None
    work_visit = any(a["kind"] == "work" for a in live)
    sent = st in ("pending", "rejected")
    open_ = sent or st == "draft"
    working = status == "in_progress" or st == "approved" or (work_visit and not open_)
    uses = bool(d) or (diag and not working and not open_ and not work_visit)
    key = "inquiry"
    if status in ("completed", "closed"):
        key = "done"
    elif working:
        key = "work"
    elif sent or (open_ and work_visit):
        key = "estimate"
    elif uses and d:
        key = "diagnosis" if any(_at(a["starts_at"]) > now or a["status"] != "confirmed" for a in d) else "estimate"
    return {"key": key, "diag": uses, "stage": NAMES[key]}


def next_step(status: str, flow: dict, appts: list[dict], agreements: list[dict]) -> str:
    """The one next step, as a short question to the professional."""
    live = [a for a in appts if a["status"] not in ("cancelled", "declined")]
    ag = latest_estimate(agreements)
    st = ag["status"] if ag else None
    if status == "closed":
        return "העבודה סגורה. אין מה לעשות בה."
    if status == "completed":
        return "העבודה הסתיימה. לשלוח ללקוח את הסיכום?"
    if flow["key"] == "work":
        if status == "in_progress":
            return "העבודה בביצוע. לסיים אותה, או להוסיף תוספת?"
        return "להתחיל את העבודה?" if any(a["kind"] == "work" for a in live) else "לקבוע מועד לעבודה?"
    if st == "pending":
        return "ההצעה אצל הלקוח. מחכים לתשובה."
    if st == "rejected":
        return "הלקוח לא אישר את ההצעה. להכין הצעה מעודכנת?"
    if flow["key"] == "diagnosis":
        return "מחכים לביקור האבחון. אחריו: מה מצאתם, והצעת מחיר."
    if flow["key"] == "estimate":
        return "האבחון הסתיים. להכין הצעת מחיר?" if st != "draft" else "ההצעה מוכנה. לשלוח ללקוח?"
    if flow["diag"]:
        return "לקבוע ביקור אבחון?"
    return "לשלוח את ההצעה ללקוח?" if st == "draft" else "להכין הצעת מחיר?"
