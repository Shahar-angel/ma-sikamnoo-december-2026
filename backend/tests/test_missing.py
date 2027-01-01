"""missing(): the one list of what a job lacks at its stage."""
from datetime import datetime, timedelta, timezone

from app.services.missing import missing, profile_missing, stage_of

NOW = datetime(2027, 1, 1, 10, tzinfo=timezone.utc)
JOB = {"status": "open", "title": "נזילה", "address": "הרצל 1"}


def at(days):
    return (NOW + timedelta(days=days)).isoformat()


def keys(job=JOB, **kw):
    diag = kw.setdefault("diag", True)
    stage = stage_of(job, list(kw.get("appts", ())), list(kw.get("agreements", ())), diag, NOW)
    return [i["key"] for i in missing(stage, job, now=NOW, **kw)]


def visit(days, kind="diagnosis", status="confirmed", **kw):
    return {"id": "v1", "kind": kind, "status": status, "starts_at": at(days), "duration_minutes": 60, "note": None, "fee_total": None, **kw}


def test_new_job_from_a_draft_required_first():
    got = missing("inquiry", {"status": "open"}, customer={}, now=NOW)
    assert [i["key"] for i in got] == ["name", "phone", "title", "address", "visit_time", "visit_note", "visit_fee"]
    assert [i["required"] for i in got] == [True, True, True, False, False, False, False]
    assert all(set(i) == {"key", "label", "question", "required", "where"} for i in got)


def test_saved_job_without_diagnosis_asks_for_the_estimate():
    assert keys(diag=False) == ["estimate_lines"]
    assert keys({"status": "open", "title": "x"}, diag=False) == ["estimate_lines", "address"]
    assert keys(diag=False, agreements=[{"status": "draft", "has_unknown": True}]) == ["estimate_prices"]


def test_diagnosis_visit_then_finding_then_estimate():
    assert keys() == ["visit_time", "visit_note", "visit_fee"]
    assert keys(appts=[visit(1, status="proposed")]) == []
    assert keys(appts=[visit(-1)]) == ["estimate_lines", "finding"]
    assert keys(appts=[visit(-1)], events=[{"source_reference": "visit_note:v1"}]) == ["estimate_lines"]
    assert keys(appts=[visit(-1)], agreements=[{"status": "pending"}]) == []


def test_work_and_finish():
    ag = [{"status": "approved"}]
    assert keys(agreements=ag) == ["work_time"]
    assert keys(agreements=ag, appts=[visit(2, kind="work")], changes=[{"status": "pending"}]) == ["open_changes"]
    assert keys({**JOB, "status": "in_progress"}, agreements=ag) == []
    assert keys({**JOB, "status": "completed"}) == ["summary"]
    assert keys({**JOB, "status": "completed"}, events=[{"event_type": "completion_summary"}]) == []
    assert keys({**JOB, "status": "closed"}) == []


def test_profile():
    assert [i["key"] for i in profile_missing(None)] == ["full_name", "business_name", "owner_phone", "owner_email"]
    assert profile_missing({"full_name": "a", "business_name": "b", "phone": "050", "owner_email": "a@b.co"}) == []
