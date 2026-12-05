"""Round 3: "קבע אבחון לאלדד ביום שלישי בעשר" is a proposal (ai_tasks) like every voice task: confirm returns the body for the visit route and writes nothing else."""
from datetime import datetime, timezone

import pytest

from app.services import ai_voice
from tests.helpers import post
from tests.test_api import mk_customer

NOW = datetime(2026, 12, 2, 8, 0, tzinfo=timezone.utc)  # Wednesday 10:00 in Israel


@pytest.fixture
def fixed(monkeypatch):
    monkeypatch.setattr(ai_voice, "now", lambda: NOW)


def test_visit_proposal_confirm_and_choice(client, fixed):
    a = mk_customer(client, full_name="אלדד כהן", phone="050-111-0001")
    b = mk_customer(client, full_name="אלדד לוי", phone="050-111-0002")
    t = post(client, "/ai/propose-visit", {"text": "קבע אבחון לאלדד ביום שלישי בעשר"}).json()
    d = t["result"]["data"]
    assert t["status"] == "completed" and (d["kind"], d["local"], d["starts_at"]) == ("diagnosis", "08.12.2026 10:00", "2026-12-08T08:00:00Z")
    assert {c["id"] for c in d["candidates"]} == {a["id"], b["id"]} and d["question"] == "מי מהם?"
    assert post(client, f"/ai/tasks/{t['id']}/confirm").status_code == 422  # two customers: a choice is required
    out = post(client, f"/ai/tasks/{t['id']}/confirm", {"customer_id": b["id"]}).json()
    assert out["prefill"] == {"customer_id": b["id"], "kind": "diagnosis", "starts_at": "2026-12-08T08:00:00Z"}


def test_visit_questions_never_guess(client, fixed):
    mk_customer(client, full_name="אלדד כהן")
    for text, q in (("קבע אבחון לאלדד", "מתי"), ("קבע אבחון ביום שלישי בעשר", "לאיזה לקוח"), ("קבע אבחון לנועה ביום שלישי בעשר", "לא מצאתי")):
        t = post(client, "/ai/propose-visit", {"text": text}).json()
        assert t["status"] == "needs_clarification" and q in t["result"]["question"], text
    assert post(client, "/ai/propose-visit", {"text": "קבע אבחון לאלדד אתמול בעשר"}).json()["status"] == "needs_clarification"  # a past time is a question, never a task
