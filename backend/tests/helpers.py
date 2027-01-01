import hashlib

from tests.conftest import A, hdr
from tests.test_api import mk_customer, mk_wo

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
PDF = b"%PDF-1.7\n" + b"x" * 64
API = "/api/v1"


def open_wo(client, who=A, **over):
    w = mk_wo(client, mk_customer(client, who)["id"], who, **over)
    r = client.patch(f"{API}/work-orders/{w['id']}", json={"status": "open"}, headers=hdr(who))
    assert r.status_code == 200, r.text
    return r.json()


def post(client, path, body=None, who=A, **kw):
    return client.post(API + path, json=body, headers=hdr(who), **kw)


def mk(client, w, kind, who=A, **over):
    """kind: agreements | permissions | changes"""
    base = {"agreements": {"total_amount": "1000.00", "terms": "תנאים <b>מלאים</b>"},
            "permissions": {"maximum_amount": "300.00", "permitted_scope": "החלפת צנרת"},
            "changes": {"description": "תוספת עבודה", "additional_amount": "100.00"}}[kind]
    r = post(client, f"/work-orders/{w['id']}/{kind}", {**base, **over}, who)
    assert r.status_code == 201, r.text
    return r.json()


def submit(client, kind, row, who=A):
    r = post(client, f"/{kind}/{row['id']}/submit", {"version": row["version"]}, who)
    assert r.status_code == 200, r.text
    return r.json()


def link(client, w, who=A):
    r = post(client, f"/work-orders/{w['id']}/portal-link", who=who)
    assert r.status_code == 201, r.text
    return r.json()["url"].split("#", 1)[1]


def ptok(token):
    return {"X-Portal-Token": token}


def view(client, token):
    r = client.get(f"{API}/portal", headers=ptok(token))
    assert r.status_code == 200, r.text
    return r.json()


def decide(client, token, kind, item, decision="approved", **over):
    body = {"type": kind, "id": item["id"], "version": item["version"], "decision": decision, "view_hash": item["view_hash"], **over}
    return client.post(f"{API}/portal/decisions", json=body, headers=ptok(token))


def sha(token):
    return hashlib.sha256(token.encode()).hexdigest()


def raw_attachment(fake, w):
    """An attachment without any event (the API no longer makes one): hidden from the customer."""
    import uuid
    row = {"id": str(uuid.uuid4()), "owner_id": w["owner_id"] if "owner_id" in w else A, "work_order_id": w["id"], "event_id": None,
           "file_name": "x.png", "file_type": "image/png", "storage_path": f"{A}/{w['id']}/{uuid.uuid4()}.png",
           "transcription_text": None, "created_at": "2026-01-01T00:00:00+00:00"}
    fake.tables["attachments"].append(row)
    return row


def asked_other_time(fake, appt_id, when=None, note=None):
    """A request for another time recorded before 1.1.2027 (the portal takes no new ones): written as the old portal wrote it."""
    rows = [r for r in fake.tables["appointments"] if r["id"] == appt_id]
    assert rows and when or note
    fake.patch("appointments", "service", rows, {"status": "change_requested", "requested_starts_at": when, "response_note": note, "responded_by": "old-link"})
