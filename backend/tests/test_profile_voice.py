"""P5 round 2: the profile by voice. A proposal in ai_tasks (task_type is free text: no migration); confirm returns only the said fields for PUT /profile."""
import pytest

from tests.conftest import A, B, hdr
from tests.helpers import API, post
from tests.test_auth import err

SAID = "קוראים לי יוסי כהן, אינסטלציה כהן, 050-1234567"


def propose(client, text):
    return post(client, "/ai/propose-profile", {"text": text})


def test_full_sentence_gives_the_three_fields(client):
    r = propose(client, SAID)
    assert r.status_code == 201
    t = r.json()
    d = t["result"]["data"]
    assert t["task_type"] == "profile" and t["status"] == "completed" and t["result"]["engine"] == "mock"
    assert (d["full_name"]["value"], d["business_name"]["value"], d["phone"]["value"]) == ("יוסי כהן", "אינסטלציה כהן", "050-1234567")
    assert d["question"] is None


def test_confirm_returns_the_putable_body_and_nothing_is_saved_before(client, fake):
    t = propose(client, SAID).json()
    before = dict(next(p for p in fake.tables["profiles"] if p["id"] == A))
    assert next(p for p in fake.tables["profiles"] if p["id"] == A) == before, "a proposal does not touch the profile"
    c = post(client, f"/ai/tasks/{t['id']}/confirm")
    assert c.status_code == 200 and c.json()["prefill"] == {"full_name": "יוסי כהן", "business_name": "אינסטלציה כהן", "phone": "050-1234567"}
    assert next(p for p in fake.tables["profiles"] if p["id"] == A) == before, "confirm saves nothing: PUT /profile does"
    put = client.put(f"{API}/profile", json=c.json()["prefill"], headers=hdr(A))
    assert put.status_code == 200 and put.json()["business_name"] == "אינסטלציה כהן"


def test_only_what_was_said_is_in_the_prefill(client):
    t = propose(client, "שמי רונית").json()
    assert post(client, f"/ai/tasks/{t['id']}/confirm").json()["prefill"] == {"full_name": "רונית"}


def test_spoken_digits_and_html_stay_text(client):
    d = propose(client, "קוראים לי <b>דן</b> כהן, אפס חמש שתיים אחת שתיים שלוש ארבע חמש שש שבע").json()["result"]["data"]
    assert d["full_name"]["value"] == "<b>דן</b> כהן" and d["phone"]["value"] == "052-1234567"


@pytest.mark.parametrize("text", ["שלום", "מה המצב אצל דנה", "050-1234567"])
def test_no_name_asks_one_question_and_keeps_no_data(client, text):
    t = propose(client, text).json()
    assert t["status"] == "needs_clarification" and t["result"]["question"] == "איך קוראים לך?" and t["result"]["data"] is None


def test_unfinished_phone_asks_for_it(client):
    d = propose(client, "קוראים לי יוסי, טלפון אפס חמש אפס").json()["result"]["data"]
    assert d["phone"]["value"] is None and d["question"] == "מה מספר הטלפון?"


def test_empty_and_long_input_refused(client):
    err(propose(client, "   "), 422, "validation_error")
    err(propose(client, "א" * 2001), 422, "validation_error")


def test_bad_phone_is_refused_at_confirm_and_nothing_is_marked(client, fake):
    t = propose(client, SAID).json()
    row = next(r for r in fake.tables["ai_tasks"] if r["id"] == t["id"])
    row["result"]["data"]["phone"]["value"] = "abc"  # a result that was edited
    err(post(client, f"/ai/tasks/{t['id']}/confirm"), 422, "invalid_task")
    assert row["status"] == "completed"


def test_another_owner_cannot_confirm(client):
    t = propose(client, SAID).json()
    assert post(client, f"/ai/tasks/{t['id']}/confirm", who=B).status_code == 404


def test_confirm_twice_is_409(client):
    t = propose(client, SAID).json()
    assert post(client, f"/ai/tasks/{t['id']}/confirm").status_code == 200
    err(post(client, f"/ai/tasks/{t['id']}/confirm"), 409, "invalid_state")
