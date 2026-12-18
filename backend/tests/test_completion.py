"""Completion round: a name before an item word, a phone corrected in the same sentence, the group fields' corrections."""
from datetime import datetime, timezone

import pytest

from app.agents import opening as O
from app.api.ai import group_fields

NOW = datetime(2026, 12, 16, 9, 0, tzinfo=timezone.utc)


@pytest.mark.parametrize("text,name,title,phone", [
    ("גילי ברז", "גילי", "ברז", None), ("גילי ברז 200", "גילי", "ברז", None), ("גילי כיור 300", "גילי", "כיור", None), ("דנה סתימה בכיור", "דנה", "סתימה בכיור", None),
    ("גילי 0501234567 לא רגע 0521234567", "גילי", None, "0521234567"),  # the name survives the correction, the last number wins
    ("גילי ברז 0501234567 לא רגע 0521234567", "גילי", "ברז", "0521234567"),
    ("גילי 050-1234567 לא רגע 052-1234567 סתימה", "גילי", "סתימה", "052-1234567"),
    ("המקלחת דולפת", None, "המקלחת דולפת", None), ("הדוד לא מחמם", None, "הדוד לא מחמם", None), ("ברז דולף", None, "ברז דולף", None),  # a problem is never a name
    ("משה לוי ברז 200", "משה לוי", "ברז", None)])
def test_a_name_before_an_item_word_and_a_corrected_phone(text, name, title, phone):
    o = O.parse(text, NOW)
    assert (o["name"], o["title"], o["phone"]) == (name, title, phone)


@pytest.mark.parametrize("kind,text,want", [
    ("profile", "קוראים לי יוסי לא רגע יוסי כהן, אינסטלציה כהן, אפס חמש אפס אחד שתיים שלוש ארבע חמש שש שבע", {"full_name": "יוסי כהן", "business_name": "אינסטלציה כהן", "phone": "050-1234567"}),
    ("profile", "קוראים לי גילי 0501234567 לא רגע 0521234567", {"full_name": "גילי", "phone": "052-1234567"}),
    ("person", "דנה לוי 0501234567 לא רגע 0521234567", {"name": "דנה לוי", "phone": "052-1234567"}),
    ("person", "דנה לוי אפס חמש שתיים אחד שתיים שלוש ארבע חמש שש שבע לא רגע אפס חמש ארבע אחד שתיים שלוש ארבע חמש שש שבע", {"name": "דנה לוי", "phone": "054-1234567"}),
    ("person", "שלום", {})])
def test_group_rules_survive_corrections(kind, text, want):
    assert group_fields(kind, text) == want


def test_the_customer_reminder_names_the_professional_and_the_business():
    from app.services.reminders import build_text
    row = {"audience": "customer", "kind": "hours_before", "appointment_kind": "work", "appointment_status": "confirmed", "local_starts_at": "16.06.2027 10:00",
           "business_name": "אינסטלציה דני", "professional_name": "דני לוי", "professional_phone": "050-111-2222", "customer_name": "דנה כהן"}
    assert "שלום דנה כהן, כאן דני לוי מאינסטלציה דני." in build_text(row)  # the database row now carries both names
    t = build_text({**row, "business_name": "דני לוי"})  # no business: the business column holds his name, said once
    assert "כאן דני לוי." in t and "מדני לוי" not in t
    assert "כאן אינסטלציה דני." in build_text({**row, "professional_name": None})  # an old row without the name keeps working
