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


