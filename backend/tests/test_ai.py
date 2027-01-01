"""AI layer: mock engine behind one interface, schema-validated output, ai_tasks only, no guessing, no invented prices."""
import ast
import json
import pathlib

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from tests.conftest import A, B, hdr, settings
from tests.helpers import API, decide, link, mk, open_wo, post, submit, view
from tests.test_auth import err
from tests.test_records import EV, up

TEXT = 'נזילה בכיור המטבח, כתובת: הרצל 5 תל אביב, לקוח: דנה לוי, טלפון 050-1234567. הערכה 500 ש"ח וגם 250.50 ₪ לחלקים'
WAV = b"RIFF\x00\x00\x00\x00WAVEfmt " + b"\x00" * 20


def propose(client, text=TEXT, who=A):
    return post(client, "/ai/propose-work-order", {"text": text}, who)


def task_row(fake, r):
    return next(t for t in fake.tables["ai_tasks"] if t["id"] == r.json()["id"])


# ---- propose ----
def test_propose_is_labelled_mock_with_sources_and_literal_amounts_only(client, fake):
    r = propose(client)
    assert r.status_code == 201, r.text
    b = r.json()
    assert b["status"] == "completed" and b["work_order_id"] is None and b["result"]["engine"] == "mock" and b["confidence"] >= 0.5
    d = b["result"]["data"]
    assert d["description"] == {"value": TEXT, "source": "original"} and d["title"]["source"] == "ai_extracted"
    assert d["address"]["value"] == "הרצל 5 תל אביב" and d["customer_name"]["value"] == "דנה לוי" and d["customer_phone"]["value"] == "050-1234567"
    assert [a["value"] for a in d["amounts_mentioned"]] == ["500.00", "250.50"] and all(a["source"] == "original" for a in d["amounts_mentioned"])
    row = task_row(fake, r)
    assert row["owner_id"] == A and row["task_type"] == "propose_work_order" and TEXT not in json.dumps(row["input_reference"])
    assert not fake.tables["work_orders"] and not fake.tables["customers"]  # a proposal creates nothing


@pytest.mark.parametrize("text", ["נזילה בכיור המטבח בדירה בקומה שניה אצל הלקוחה היום בבוקר", "אצל משפחת כהן צריך להחליף ברז ולבדוק צנרת 3 חדרים"])
def test_mock_never_invents_a_price(client, text):
    d = propose(client, text).json()["result"]["data"]
    assert d["amounts_mentioned"] == []
    assert "₪" not in json.dumps(d, ensure_ascii=False).replace(text, "")  # nothing but the user's own words carries an amount


def test_low_confidence_asks_instead_of_guessing(client, fake):
    r = propose(client, "תקלה")
    b = r.json()
    assert r.status_code == 201 and b["status"] == "needs_clarification" and b["confidence"] < 0.5
    assert b["result"]["question"] and b["result"]["data"] is None and "תקלה" not in json.dumps(b["result"], ensure_ascii=False)


@pytest.mark.parametrize("body", [{"text": ""}, {"text": "  "}, {"text": "x" * 3001}, {}, {"text": "x", "owner_id": A}, {"text": 5}])
def test_input_limits(client, fake, body):
    err(post(client, "/ai/propose-work-order", body), 422, "validation_error")
    assert not fake.tables["ai_tasks"]


class Bad:
    name = "bad"

    def __init__(self, out):
        self.out = out

    async def run(self, task, data):
        if isinstance(self.out, Exception):
            raise self.out
        return self.out


GOOD = {"engine": "mock", "confidence": 0.9, "question": None}
BAD_OUTPUTS = [
    {**GOOD, "data": {"title": {"value": "x", "source": "ai_extracted"}}},  # missing fields
    {**GOOD, "confidence": 1.5, "data": {}}, {**GOOD, "confidence": "high", "data": {}}, {"engine": "mock"}, "text", None,
    {**GOOD, "data": {"title": {"value": "x", "source": "made_up"}, "description": {"value": "y", "source": "original"},
                      "address": {"value": None, "source": "ai_extracted"}, "customer_name": {"value": None, "source": "ai_extracted"},
                      "customer_phone": {"value": None, "source": "ai_extracted"}, "amounts_mentioned": []}},  # bad source label
    {**GOOD, "data": {"title": {"value": "x", "source": "ai_extracted"}, "description": {"value": "y", "source": "original"},
                      "address": {"value": None, "source": "ai_extracted"}, "customer_name": {"value": None, "source": "ai_extracted"},
                      "customer_phone": {"value": None, "source": "ai_extracted"},
                      "amounts_mentioned": [{"value": "900.00", "quote": "x", "source": "ai_inference"}]}},  # an amount must be original
    RuntimeError("boom with customer text דנה"),
]


@pytest.mark.parametrize("out", BAD_OUTPUTS)
def test_invalid_engine_output_is_failed_and_not_stored(client, fake, out, caplog):
    client.app.state.engine = Bad(out)
    r = propose(client)
    assert r.status_code == 201 and r.json()["status"] == "failed" and r.json()["result"] is None
    assert fake.tables["ai_tasks"][0]["result"] is None and "דנה" not in caplog.text
    assert client.post(f"{API}/ai/tasks/{r.json()['id']}/confirm", headers=hdr()).status_code == 409  # a failed task cannot be confirmed


# ---- confirm and dismiss ----
def test_confirm_marks_task_and_returns_prefill_creating_nothing(client, fake):
    t = propose(client).json()
    n = len(fake.log)
    r = post(client, f"/ai/tasks/{t['id']}/confirm")
    assert r.status_code == 200 and r.json()["status"] == "confirmed"
    assert r.json()["prefill"] == {"title": TEXT[:len(r.json()["prefill"]["title"])], "description": TEXT, "address": "הרצל 5 תל אביב",
                                   "customer_name": "דנה לוי", "customer_phone": "050-1234567",
                                       "items": [{"kind": "labor", "description": "עבודה", "amount": "500.00"}, {"kind": "part", "description": "חלקים", "amount": "250.50"}], "add_vat": True, "add_vat_source": "ai_inference"}
    writes = {e[1] for e in fake.log[n:] if e[0] != "GET"}
    assert writes == {"ai_tasks"} and not fake.tables["work_orders"]
    err(post(client, f"/ai/tasks/{t['id']}/confirm"), 409, "invalid_state")
    err(post(client, f"/ai/tasks/{t['id']}/dismiss"), 409, "invalid_state")


def test_dismiss_and_clarification_cannot_be_confirmed_and_isolation(client, fake):
    ok, ask = propose(client).json(), propose(client, "תקלה").json()
    err(post(client, f"/ai/tasks/{ask['id']}/confirm"), 409, "invalid_state")
    assert post(client, f"/ai/tasks/{ask['id']}/dismiss").json()["status"] == "dismissed"
    err(post(client, f"/ai/tasks/{ok['id']}/confirm", who=B), 404, "not_found")
    err(post(client, f"/ai/tasks/{ok['id']}/dismiss", who=B), 404, "not_found")
    assert post(client, f"/ai/tasks/{ok['id']}/dismiss").status_code == 200
    err(post(client, f"/ai/tasks/{ok['id']}/confirm"), 409, "invalid_state")


# ---- work order tasks ----
def test_analyze_extracts_missing_contradictions(client, fake):
    w = open_wo(client)
    post(client, f"/work-orders/{w['id']}/events", {**EV, "description": "מצאתי צנרת ישנה, עלות 300 ש\"ח"})
    post(client, f"/work-orders/{w['id']}/events", {**EV, "event_type": "customer_communication", "description": "הלקוח דיבר על 400 ₪"})
    n = len(fake.log)
    r = post(client, f"/work-orders/{w['id']}/ai/analyze")
    d = r.json()["result"]["data"]
    assert r.status_code == 201 and r.json()["work_order_id"] == w["id"] and r.json()["task_type"] == "analyze"
    assert {f["text"] for f in d["missing"]} == {"אין הסכם מאושר", "אין אבחון ראשוני בתיעוד"}
    assert "300.00, 400.00" in d["contradictions"][0]["text"] and d["contradictions"][0]["source"] == "ai_inference"
    assert d["additional_work"] and d["additional_work"][0]["source"] == "ai_extracted"
    assert {e[1] for e in fake.log[n:] if e[0] != "GET"} == {"ai_tasks"}
    err(post(client, f"/work-orders/{w['id']}/ai/analyze", who=B), 404, "not_found")
    empty = open_wo(client)
    assert post(client, f"/work-orders/{empty['id']}/ai/analyze").json()["status"] == "needs_clarification"


def approved_permission(client, w, **over):
    p = submit(client, "permissions", mk(client, w, "permissions", **over))
    tok = link(client, w)
    assert decide(client, tok, "permission", view(client, tok)["permissions"][0]).status_code == 200
    return p


def test_check_permission_suggests_only(client, fake):
    w = open_wo(client)
    path = f"/work-orders/{w['id']}/ai/check-permission"
    c = mk(client, w, "changes", description="החלפת צנרת נוספת", additional_amount="100.00")
    out = post(client, path, {"change_id": c["id"]}).json()
    assert out["result"]["data"]["suggestion"] == "outside_scope" and out["status"] == "completed"  # no approved permission
    p = approved_permission(client, w)
    fit = post(client, path, {"change_id": c["id"]}).json()["result"]["data"]
    assert fit["suggestion"] == "within_scope" and fit["permission_id"] == p["id"] and fit["reasons"][0]["source"] == "ai_inference"
    big = mk(client, w, "changes", description="החלפת צנרת גדולה", additional_amount="900.00")
    assert post(client, path, {"change_id": big["id"]}).json()["result"]["data"]["suggestion"] == "outside_scope"
    odd = mk(client, w, "changes", description="צביעת קירות", additional_amount="10.00")
    ask = post(client, path, {"change_id": odd["id"]}).json()
    assert ask["status"] == "needs_clarification" and ask["result"]["question"] and ask["result"]["data"] is None
    assert {x["status"] for x in fake.tables["change_requests"]} == {"draft"}  # nothing was applied
    assert not [a for a in fake.tables["audit_log"] if a["action"] in ("permission_applied", "permission_refused")]


def test_check_permission_references_and_isolation(client):
    w, other = open_wo(client), open_wo(client)
    c = mk(client, w, "changes")
    oc = mk(client, other, "changes")
    path = f"/work-orders/{w['id']}/ai/check-permission"
    err(post(client, path, {"change_id": oc["id"]}), 404, "not_found")  # another job's change
    err(post(client, path, {"change_id": c["id"]}, B), 404, "not_found")
    err(post(client, path, {"change_id": c["id"], "permission_id": oc["id"]}), 422, "invalid_reference")
    err(post(client, path, {"change_id": c["id"], "extra": 1}), 422, "validation_error")


def test_draft_kinds_use_only_given_numbers_and_stay_drafts(client, fake):
    w = open_wo(client)
    path = f"/work-orders/{w['id']}/ai/draft"
    submit(client, "agreements", mk(client, w, "agreements"))
    tok = link(client, w)
    decide(client, tok, "agreement", view(client, tok)["agreements"][0])
    d = post(client, path, {"kind": "completion_summary"}).json()
    assert d["task_type"] == "completion_summary" and "1000.00" in d["result"]["data"]["text"] and d["result"]["data"]["source"] == "ai_inference"
    assert "mock" in d["result"]["data"]["text"] and d["result"]["engine"] == "mock"
    m = post(client, path, {"kind": "message", "notes": "אגיע מחר"}).json()
    assert m["status"] == "completed" and "אגיע מחר" in m["result"]["data"]["text"]
    assert post(client, path, {"kind": "message"}).json()["status"] == "needs_clarification"
    assert post(client, path, {"kind": "approval_request", "notes": "תוספת"}).json()["task_type"] == "approval_request"
    err(post(client, path, {"kind": "contract"}), 422, "validation_error")
    err(post(client, path, {"kind": "message", "notes": "x" * 2001}), 422, "validation_error")
    err(post(client, path, {"kind": "message"}, B), 404, "not_found")
    assert not fake.tables["notifications"] and [t["kind"] for t in fake.tables["portal_tokens"]].count("link") == 1  # nothing sent, no link made


def test_transcribe_is_mock_and_audio_only(client, fake):
    w = open_wo(client)
    audio, image = up(client, w, WAV).json(), up(client, w).json()
    r = post(client, f"/attachments/{audio['id']}/transcribe")
    assert r.status_code == 201 and r.json()["status"] == "needs_clarification" and r.json()["result"]["engine"] == "mock"
    assert all(a["transcription_text"] is None for a in fake.tables["attachments"])
    err(post(client, f"/attachments/{image['id']}/transcribe"), 422, "not_audio")
    err(post(client, f"/attachments/{audio['id']}/transcribe", who=B), 404, "not_found")


def test_task_confirm_for_completion_summary_flows_into_summary_route(client, fake):
    w = open_wo(client)
    client.post(f"{API}/work-orders/{w['id']}/complete", headers=hdr())
    d = post(client, f"/work-orders/{w['id']}/ai/draft", {"kind": "completion_summary"}).json()
    text = d["result"]["data"]["text"]
    r = post(client, f"/work-orders/{w['id']}/completion-summary", {"text": text + " (נערך)", "ai_task_id": d["id"]})
    assert r.status_code == 201 and task_row(fake, type("R", (), {"json": lambda self: d})())["status"] == "confirmed"


# ---- engine selection and isolation ----
def test_unknown_engine_is_a_startup_error(fake):
    for name in ("gpt", "", "MOCK2"):
        with pytest.raises(RuntimeError, match="not available"):
            create_app(settings(ai_engine=name), fake.transport())


def test_default_engine_is_mock(client):
    assert client.app.state.engine.name == "mock" and client.app.state.settings.ai_engine == "mock"


def test_agents_import_nothing_from_services_api_or_network():
    root = pathlib.Path(__file__).parents[1] / "app" / "agents"
    files = list(root.glob("*.py"))
    assert len(files) >= 2
    forbidden = ("app.services", "app.api", "app.core", "httpx", "requests", "supabase", "urllib", "socket", "subprocess", "os")
    for f in files:
        for node in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            mods = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""] if isinstance(node, ast.ImportFrom) else []
            for m in mods:
                assert not any(m == x or m.startswith(x + ".") for x in forbidden), f"{f.name} imports {m}"
