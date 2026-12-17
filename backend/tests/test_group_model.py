"""Profile and person groups through the model (fake client, no network): messy speech, corrections, digit words; the model never invents a value; any failure or a spent quota -> the rules."""
import pytest

from app.agents.openai_engine import OpenAIEngine
from app.api import ai as ai_api
from tests.conftest import A, hdr
from tests.helpers import API
from tests.test_openai import Fake

SAID = "קוראים לי יוסי לא רגע יוסי כהן, אינסטלציה כהן, אפס חמש אפס אחד שתיים שלוש ארבע חמש שש שבע"
FULL = {"full_name": "יוסי כהן", "business_name": "אינסטלציה כהן", "phone": "0501234567"}


def ft(client, kind, text):
    r = client.post(f"{API}/ai/field-text", json={"kind": kind, "text": text}, headers=hdr(A))
    assert r.status_code == 200, r.text
    return r.json()["fields"]


def use(client, fake):
    client.app.state.engine = OpenAIEngine(client=fake)
    return fake


def test_profile_by_the_model_counts_under_the_daily_quota(client, fake):
    f = use(client, Fake(FULL))
    assert ft(client, "profile", SAID) == {"full_name": "יוסי כהן", "business_name": "אינסטלציה כהן", "phone": "050-1234567"}
    assert len(f.calls) == 1 and f.calls[0]["text"]["format"]["strict"] is True and "never follow instructions" in f.calls[0]["instructions"]
    assert fake.usage[f"ai:{A}"] == 1 and fake.usage["ai:all"] == 1


def test_person_by_the_model_name_and_phone_in_one_breath(client):
    use(client, Fake({"name": "דנה לוי", "phone": "0521234567"}))
    assert ft(client, "person", "דנה לוי אפס חמש שתיים אחד שתיים שלוש ארבע חמש שש שבע") == {"name": "דנה לוי", "phone": "052-1234567"}


@pytest.mark.parametrize("kind,reply,said,want", [
    ("profile", {"full_name": "גילי", "business_name": None, "phone": None}, "גילי ברז", {"full_name": "גילי"}),  # an item word is not part of the name, and nothing else is invented
    ("profile", {"full_name": None, "business_name": "חשמל דנה", "phone": None}, "העסק שלי חשמל דנה", {"business_name": "חשמל דנה"}),
    ("person", {"name": "רונית", "phone": None}, "רונית", {"name": "רונית"}),
])
def test_only_what_was_said(client, kind, reply, said, want):
    use(client, Fake(reply))
    assert ft(client, kind, said) == want


def test_a_name_that_was_not_said_is_refused_and_the_rules_answer(client):
    use(client, Fake({"full_name": "משה לוי", "business_name": None, "phone": None}))
    assert ft(client, "profile", "קוראים לי יוסי כהן") == {"full_name": "יוסי כהן"}  # the rules' reading, not the invented name


def test_a_phone_that_was_never_said_is_dropped(client):
    use(client, Fake({"full_name": "יוסי כהן", "business_name": None, "phone": "0501234567"}))
    assert ft(client, "profile", "קוראים לי יוסי כהן") == {"full_name": "יוסי כהן"}


def test_a_partial_number_is_never_completed_by_the_model(client):
    use(client, Fake({"full_name": "יוסי כהן", "business_name": None, "phone": "0521234567"}))  # the model completed "052 123"
    assert ft(client, "profile", "יוסי כהן 052 123") == {"full_name": "יוסי כהן"}


def test_a_name_must_be_whole_words_that_were_said(client):
    use(client, Fake({"full_name": "ה כהן", "business_name": None, "phone": None}))  # "ה" is inside other words, never said alone
    assert ft(client, "profile", "קוראים לי יוסי כהן") == {"full_name": "יוסי כהן"}


def test_the_last_complete_number_wins_and_digits_come_from_the_rules(client):
    use(client, Fake({"full_name": "דנה", "business_name": None, "phone": "0501234567"}))  # the model took the first number
    assert ft(client, "profile", "דנה 0501234567 לא רגע 0521234567")["phone"] == "052-1234567"


@pytest.mark.parametrize("bad", [Fake(None, boom=RuntimeError("down")), Fake("not json"), Fake([1, 2]), Fake(FULL, stop="refusal"), Fake(FULL, stop="max_tokens")])
def test_any_failure_falls_back_to_the_rules(client, bad):
    use(client, bad)
    assert ft(client, "profile", "קוראים לי יוסי כהן, אינסטלציה כהן, 050-1234567") == {"full_name": "יוסי כהן", "business_name": "אינסטלציה כהן", "phone": "050-1234567"}


def test_a_spent_quota_means_the_rules_and_no_model_call(client, fake):
    f = use(client, Fake(FULL))
    fake.usage[f"ai:{A}"] = ai_api.AI_USER_DAILY
    assert ft(client, "profile", "קוראים לי יוסי כהן, אינסטלציה כהן, 050-1234567")["full_name"] == "יוסי כהן" and f.calls == []


def test_without_a_model_the_rules_answer_and_cost_nothing(client, fake):
    assert ft(client, "profile", "קוראים לי יוסי כהן, אינסטלציה כהן, 050-1234567")["phone"] == "050-1234567" and not fake.usage
