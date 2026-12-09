"""Final pre-MVP fixes: an address is never a priced thing; the diagnosis fee keeps its VAT."""
from datetime import datetime, timezone

import pytest

from app.agents import extract as X
from app.agents import opening as O

NOW = datetime(2026, 12, 9, 8, 0, tzinfo=timezone.utc)


@pytest.mark.parametrize("text, address", [
    ("אבי כהן, הגפן 5, ברז 199", "הגפן 5"),
    ("אבי כהן ברז 199 הגפן 5 רעננה", "הגפן 5 רעננה"),
    ("ברז 199 הגפן 5", "הגפן 5"),
    ("אבי כהן 050-1234567\nהגפן 5 רעננה\nנזילה\nברז 199", "הגפן 5 רעננה"),
    ("אבי כהן ברז 199 ושעת עבודה 100 הגפן 5", "הגפן 5"),
    ("ברז 199", None),
])
def test_rules_never_make_a_priced_thing_an_address(text, address):
    o = O.parse(text, NOW)
    assert o["address"] == address
    assert any(i["amount"] == "199.00" or i["amount"] == "100.00" for i in o["items"])
    assert "199" not in (o["address"] or "") and "100" not in (o["address"] or "")


def test_split_priced():
    assert O.split_priced("ברז 199") == (None, [("ברז", "199")])
    assert O.split_priced("הגפן 5, עבודה 100") == ("הגפן 5", [("עבודה", "100")])
    assert O.split_priced("הגפן 5 רעננה") == ("הגפן 5 רעננה", [])
    assert O.split_priced(None) == (None, [])


def raw(**over):
    base = {"customer_name": "אבי כהן", "customer_phone": None, "address": None, "title": "נזילה", "items": [], "vat": "not_said", "visit_kind": None,
            "visit_local_datetime": None, "diagnosis_fee": None, "internal_note": None, "unsure": []}
    return {**base, **over}


def test_model_address_that_is_an_item_becomes_an_item():
    _, _, d = X.build(raw(address="ברז 199"), "אבי כהן ברז 199", NOW)
    assert d["address"]["value"] is None
    assert [(i["description"], i["amount"]) for i in d["items"]] == [("ברז", "199.00")]
    _, _, d = X.build(raw(address="ברז 199, הגפן 5", items=[{"kind": "part", "description": "ברז", "amount": "199"}]), "x", NOW)
    assert d["address"]["value"] == "הגפן 5" and len(d["items"]) == 1  # not twice


def test_model_diagnosis_fee_keeps_its_vat_with_no_items():
    d = X.build(raw(visit_kind="diagnosis", visit_local_datetime="2026-12-15T10:00", diagnosis_fee="100"), "אבחון 100", NOW)[2]
    assert d["items"] == [] and d["diagnosis"]["net_amount"] == "100.00" and d["diagnosis"]["add_vat"] is True
    d = X.build(raw(visit_kind="diagnosis", visit_local_datetime="2026-12-15T10:00", diagnosis_fee="100", vat="no_vat"), "אבחון 100 בלי מעמ", NOW)[2]
    assert d["diagnosis"]["add_vat"] is False


def test_bill_fee_row_shows_net_vat_and_total():
    from app.services.bill import fee_row
    assert fee_row({"net_amount": "100.00", "fee_total": "118.00", "vat_rate": "18.00"}) == {"amount": "118.00", "net": "100.00", "vat_rate": "18.00", "vat_amount": "18.00", "vat_included": True, "note": "separate"}
    assert fee_row({"net_amount": "100.00", "fee_total": "100.00", "vat_rate": None}) == {"amount": "100.00", "net": "100.00", "vat_rate": None, "vat_amount": None, "vat_included": False, "note": "separate"}
