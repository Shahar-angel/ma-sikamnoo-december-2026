"""One bill: the approved lines, the additions marked pending or approved, one VAT and one total; and the card follows a customer's decision."""
from tests.conftest import A, hdr
from tests.helpers import API, decide, link, open_wo, post, submit, view
from tests.test_auth import err  # noqa: F401

ITEMS = [{"kind": "part", "description": "ברז", "amount": "200.00"}, {"kind": "labor", "description": "עבודה", "amount": "100.00"}]


def setup(client):
    w = open_wo(client)
    ag = post(client, f"/work-orders/{w['id']}/agreements", {"items": [{"kind": "labor", "description": "צינור", "amount": "300.00"}], "add_vat": True, "is_estimate": True, "terms": "הצעה"}).json()
    submit(client, "agreements", ag)
    t = link(client, w)
    assert decide(client, t, "agreement", view(client, t)["agreements"][0]).status_code == 200
    return w, t


def card(client, w):
    return client.get(f"{API}/customers/{w['customer_id']}/summary", headers=hdr(A)).json()["current_work"]


def test_addition_is_only_its_own_items_and_one_total(client):
    w, t = setup(client)
    ch = post(client, f"/work-orders/{w['id']}/changes", {"description": "ברז, עבודה", "items": ITEMS, "add_vat": True}).json()
    submit(client, "changes", ch)
    b = view(client, t)["bill"]
    assert [l["amount"] for l in b["lines"]] == ["300.00"]  # the estimate's lines
    [c] = b["changes"]
    assert [(l["kind"], l["description"], l["amount"]) for l in c["lines"]] == [("part", "ברז", "200.00"), ("labor", "עבודה", "100.00")]
    assert c["basis"] == "pending" and c["amount"] == "354.00" and c["vat_amount"] == "54.00"
    assert (b["total"], b["pending_total"], b["grand_total"], b["vat_total"]) == ("354.00", "354.00", "708.00", "108.00")
    assert client.get(f"{API}/work-orders/{w['id']}/bill", headers=hdr(A)).json() == b  # the professional sees the same bill


def test_card_follows_the_customers_decision(client):
    w, t = setup(client)
    ch = post(client, f"/work-orders/{w['id']}/changes", {"description": "ברז, עבודה", "items": ITEMS, "add_vat": True}).json()
    submit(client, "changes", ch)
    c = card(client, w)
    assert (c["agreed_total"], c["pending_total"], c["pending"]) == ("354.00", "354.00", ["awaiting_customer"])
    assert [(a["status"], a["amount"]) for a in c["additions"]] == [("pending", "354.00")]
    assert decide(client, t, "change_request", view(client, t)["changes"][0]).status_code == 200
    c = card(client, w)
    assert (c["agreed_total"], c["pending_total"], c["pending"]) == ("708.00", "0.00", [])
    assert [(a["status"], a["amount"]) for a in c["additions"]] == [("approved", "354.00")]
    b = view(client, t)["bill"]
    assert (b["total"], b["pending_total"], b["grand_total"]) == ("708.00", "0.00", "708.00") and b["changes"][0]["basis"] == "approved"
    # the decision is a customer event: it is what home's "חדש מהלקוחות" lists
    news = client.get(f"{API}/customer-news", headers=hdr(A)).json()["items"]
    assert any("הלקוח אישר" in n["text"] and n["work_order_id"] == w["id"] for n in news)
