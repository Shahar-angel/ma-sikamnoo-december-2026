"""MVP finish: the accessibility contact, visit notes (internal / shown), and the completion summary with the bill on the portal. Made-up data only."""
from tests.conftest import hdr
from tests.helpers import API, decide, link, open_wo, post, ptok, submit, view
from tests.test_auth import err

CONTACT = {"a11y_contact_name": "רכז בדוי", "a11y_contact_phone": "050-0000000", "a11y_contact_email": "a11y@example.test"}


def put(client, **over):
    return client.put(f"{API}/profile", json={"full_name": "דני לוי", **over}, headers=hdr())


def test_a11y_contact_saved_kept_by_partial_save_and_validated(client):
    r = put(client, **CONTACT)
    assert r.status_code == 200 and {k: r.json()[k] for k in CONTACT} == CONTACT
    assert {k: put(client, full_name="דני").json()[k] for k in CONTACT} == CONTACT  # the voice save sends none: unchanged
    assert put(client, a11y_contact_email="not-an-email").status_code == 422
    assert put(client, a11y_contact_name="<b>x</b>" * 30).status_code == 422


def test_portal_shows_the_professionals_a11y_contact(client):
    put(client, **CONTACT)
    w = open_wo(client)
    prof = view(client, link(client, w))["professional"]
    assert {k: prof[k] for k in CONTACT} == CONTACT


def test_visit_notes_internal_by_default_shown_only_when_chosen(client):
    w = open_wo(client)
    ev = f"/work-orders/{w['id']}/events"
    internal = post(client, ev, {"event_type": "system", "description": "הערה <b>פנימית</b>", "source_type": "original", "source_reference": "visit_note:1", "visibility": "internal"})
    shown = post(client, ev, {"event_type": "work_progress", "description": "החלפתי ברז", "source_type": "original", "source_reference": "visit_note:2"})
    assert internal.status_code == 201 and shown.status_code == 201 and shown.json()["visibility"] == "customer"
    # a note can never be hidden under a business event type
    err(post(client, ev, {"event_type": "work_progress", "description": "x", "source_type": "original", "visibility": "internal"}), 422, "validation_error")
    texts = [e["description"] for e in view(client, link(client, w))["events"]]
    assert texts == ["החלפתי ברז"]


def test_completion_summary_and_bill_reach_the_portal(client):
    w = open_wo(client)
    a = post(client, f"/work-orders/{w['id']}/agreements", {"items": [{"kind": "labor", "description": "עבודה", "amount": "200"}], "add_vat": True, "is_estimate": True, "terms": "הערכה"}).json()
    submit(client, "agreements", a)
    tok = link(client, w)
    assert decide(client, tok, "agreement", view(client, tok)["agreements"][-1]).status_code == 200
    assert post(client, f"/work-orders/{w['id']}/complete").status_code == 200
    assert post(client, f"/work-orders/{w['id']}/completion-summary", {"text": "החלפתי סיפון\nבדקתי, אין נזילה"}).status_code == 201
    b = view(client, tok)["bill"]
    assert b["total"] == "236.00" and b["summary_text"] == "החלפתי סיפון\nבדקתי, אין נזילה"
    assert client.get(f"{API}/work-orders/{w['id']}/bill", headers=hdr()).json() == b
    assert client.get(f"{API}/portal", headers=ptok(tok)).status_code == 200
