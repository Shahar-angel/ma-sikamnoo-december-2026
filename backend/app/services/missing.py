"""The ONE list of what a job (and the profile) still lacks at its stage (docs/LAUNCH_ROUND.md D). The agent asks it, the screens show it.
Pure: rows (or a draft's partial dicts) in, ordered items out: {key, label, question, required, where}. Required items come first."""
from datetime import datetime, timedelta, timezone

from app.services.agent.flow import flow_of, latest_estimate

# where: the place a screen opens to fill it in: customer | job | visit | note | estimate | changes | finish | profile
_ITEMS = {
    "name": ("שם הלקוח", "מה שם הלקוח?", True, "customer"),
    "phone": ("טלפון הלקוח", "מה הטלפון של הלקוח?", True, "customer"),
    "title": ("מה העבודה", "מה צריך לעשות?", True, "job"),
    "address": ("כתובת העבודה", "מה הכתובת של העבודה?", False, "job"),
    "visit_time": ("מועד לביקור", "מתי אפשר לבוא? תאריך ושעה.", False, "visit"),
    "visit_note": ("מה להביא", "מה צריך להביא לביקור?", False, "visit"),
    "visit_fee": ("עלות הביקור", "כמה עולה הביקור, או שהוא בלי תשלום?", False, "visit"),
    "finding": ("מה נמצא בביקור", "מה מצאתם בביקור?", False, "note"),
    "estimate_lines": ("שורות ומחירים להצעה", "מה הפריטים ומה המחירים?", True, "estimate"),
    "estimate_prices": ("מחירים שחסרים בהצעה", "מה המחיר של מה שעוד בלי מחיר?", True, "estimate"),
    "work_time": ("מועד לעבודה", "מתי עושים את העבודה?", True, "visit"),
    "open_changes": ("תוספות שלא נסגרו", "יש תוספת שלא נסגרה. מה עושים איתה?", False, "changes"),
    "summary": ("סיכום העבודה", "מה עשיתם בעבודה?", False, "finish"),
    "full_name": ("השם שלך", "מה השם שלך?", True, "profile"),
    "business_name": ("שם העסק", "מה שם העסק?", False, "profile"),
    "owner_phone": ("הטלפון שלך", "מה הטלפון שלך? הלקוחות רואים אותו.", False, "profile"),
    "owner_email": ("האימייל שלך", "מה האימייל שלך?", False, "profile"),
}


def item(key: str) -> dict:
    label, question, required, where = _ITEMS[key]
    return {"key": key, "label": label, "question": question, "required": required, "where": where}


def _ordered(keys: list[str]) -> list[dict]:
    return sorted((item(k) for k in keys), key=lambda i: not i["required"])  # stable: the order of the work inside each half


def _at(s) -> datetime:
    return datetime.fromisoformat(str(s).replace("Z", "+00:00"))


def profile_missing(profile: dict | None) -> list[dict]:
    p = profile or {}
    return _ordered([key for key, field in (("full_name", "full_name"), ("business_name", "business_name"), ("owner_phone", "phone"), ("owner_email", "owner_email")) if not p.get(field)])


def stage_of(job: dict, appts: list[dict], agreements: list[dict], diag: bool, now: datetime) -> str:
    """inquiry | diagnosis | estimate | work | done, as the stage line shows it."""
    return flow_of(job.get("status") or "open", appts, agreements, diag, now)["key"]


def missing(stage: str, job: dict, *, customer: dict | None = None, appts: list[dict] = (), agreements: list[dict] = (),
            changes: list[dict] = (), events: list[dict] = (), diag: bool = True, now: datetime | None = None) -> list[dict]:
    """`stage` from stage_of. A closed job lacks nothing. `customer` is given only while the customer is not saved yet (a draft)."""
    now = now or datetime.now(timezone.utc)
    status = job.get("status")
    if status == "closed":
        return []
    keys = []
    if customer is not None:
        keys += [k for k, f in (("name", "full_name"), ("phone", "phone")) if not customer.get(f)]
    if not job.get("title"):
        keys.append("title")
    if stage == "done":
        if not any(e.get("event_type") == "completion_summary" for e in events):
            keys.append("summary")
        return _ordered(keys)
    if not job.get("address"):
        keys.append("address")
    live = sorted((a for a in appts if a["status"] not in ("cancelled", "declined")), key=lambda a: _at(a["starts_at"]))
    end = lambda a: _at(a["starts_at"]) + timedelta(minutes=a.get("duration_minutes") or 60)
    ag = latest_estimate(list(agreements))
    if stage == "work":
        if job.get("status") != "in_progress" and not any(a["kind"] == "work" for a in live):
            keys.append("work_time")
        if any(c["status"] in ("draft", "pending") for c in changes):
            keys.append("open_changes")
        return _ordered(keys)
    # before the work: the visit, what was found in it, the estimate
    if stage in ("inquiry", "diagnosis") and diag and not live:
        keys += ["visit_time", "visit_note", "visit_fee"]  # one action sets all three; a visit already set cannot be edited, so nothing is asked about it
    seen = [a for a in live if a["kind"] == "diagnosis" and a["status"] == "confirmed" and end(a) <= now]
    if seen and not any((e.get("source_reference") or "").startswith(f"visit_note:{seen[-1]['id']}") for e in events) and (not ag or ag["status"] == "draft"):
        keys.append("finding")
    if stage == "estimate" or (stage == "inquiry" and not diag):
        if not ag:
            keys.append("estimate_lines")
        elif ag["status"] == "draft" and ag.get("has_unknown"):
            keys.append("estimate_prices")
    return _ordered(keys)


async def of_job(sb, job: dict, diag: bool) -> list[dict]:
    """The same for a saved job, from the database."""
    scope = {"work_order_id": f"eq.{job['id']}"}
    rows = {t: await sb.select(t, {**scope, "order": "created_at.desc,id.desc", "limit": "200"}) for t in ("appointments", "work_agreements", "change_requests", "work_events")}
    now = datetime.now(timezone.utc)
    return missing(stage_of(job, rows["appointments"], rows["work_agreements"], diag, now), job, appts=rows["appointments"],
                   agreements=rows["work_agreements"], changes=rows["change_requests"], events=rows["work_events"], diag=diag, now=now)
