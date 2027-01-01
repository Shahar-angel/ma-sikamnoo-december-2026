"""One recording fills the name, the business and the phone (docs/MAIN_PLUS.md). The e-mail has its own field and recording."""
import pytest

from tests.conftest import A, hdr
from tests.helpers import API


def ft(client, kind, text):
    r = client.post(f"{API}/ai/field-text", json={"kind": kind, "text": text}, headers=hdr(A))
    assert r.status_code == 200, r.text
    return r.json()["fields"]


COHEN = {"full_name": "יוסי כהן", "business_name": "אינסטלציה כהן", "phone": "050-1234567"}


@pytest.mark.parametrize("said", [
    "קוראים לי יוסי כהן, אינסטלציה כהן, 050-1234567",
    "קוראים לי יוסי כהן אינסטלציה כהן אפס חמש אפס אחת שתיים שלוש ארבע חמש שש שבע",
    "אינסטלציה כהן, קוראים לי יוסי כהן, 050-1234567",
    "אינסטלציה כהן קוראים לי יוסי כהן טלפון 0501234567",
    "יוסי כהן אינסטלציה כהן 050-1234567",
    "העסק שלי אינסטלציה כהן, שמי יוסי כהן, נייד 050-1234567",
    "שם העסק אינסטלציה כהן והטלפון 050-1234567 קוראים לי יוסי כהן",
])
def test_the_three_in_one_breath_in_any_order(client, said):
    assert ft(client, "profile", said) == COHEN


@pytest.mark.parametrize("said,biz", [
    ("קוראים לי דנה לוי, שיפוצים ועבודות גבס בצפון", "שיפוצים ועבודות גבס בצפון"),
    ("העסק שלי נקרא הבית של הצבע, קוראים לי דנה לוי", "הבית של הצבע"),
    ("אני דנה לוי, אני מאינסטלציה לוי ובניו", "אינסטלציה לוי ובניו"),
    ("חשמל ומיזוג האחים לוי, קוראים לי דנה לוי", "חשמל ומיזוג האחים לוי"),
])
def test_business_names_of_several_words_before_or_after_the_name(client, said, biz):
    got = ft(client, "profile", said)
    assert got["full_name"] == "דנה לוי" and got["business_name"] == biz


def test_nothing_is_invented(client):
    assert ft(client, "profile", "קוראים לי יוסי כהן") == {"full_name": "יוסי כהן"}
    assert ft(client, "profile", "העסק שלי חשמל דנה") == {"business_name": "חשמל דנה"}
    assert ft(client, "profile", "אפס חמש אפס") == {}
