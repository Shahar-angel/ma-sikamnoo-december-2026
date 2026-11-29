import uuid

import pytest

from tests.conftest import A, B, hdr
from tests.test_auth import err

CUST = {"full_name": "דנה כהן", "phone": "050-123-4567", "address": "רחוב הרצל 1, תל אביב"}


def mk_customer(client, who=A, **over):
    r = client.post("/api/v1/customers", json={**CUST, **over}, headers=hdr(who))
    assert r.status_code == 201, r.text
    return r.json()


def mk_wo(client, cid, who=A, **over):
    r = client.post("/api/v1/work-orders", json={"customer_id": cid, "title": "תיקון ברז", **over}, headers=hdr(who))
    assert r.status_code == 201, r.text
    return r.json()


# profile
def test_profile_get_put_patch_then_insert(client, fake):
    assert client.get("/api/v1/profile", headers=hdr()).json()["full_name"] == "x"
    r = client.put("/api/v1/profile", json={"full_name": " ישראל ", "phone": "050-000-0000"}, headers=hdr())
    assert r.status_code == 200 and r.json()["full_name"] == "ישראל"
    new = str(uuid.uuid4())
    r = client.put("/api/v1/profile", json={"full_name": "חדש"}, headers=hdr(new))
    assert r.status_code == 200
    methods = [m for m, t, *_ in fake.log if t == "profiles"][-2:]
    assert methods == ["PATCH", "POST"]  # never an upsert
    assert client.get("/api/v1/profile", headers=hdr(str(uuid.uuid4()))).status_code == 404


# customers
def test_customer_crud_and_owner_from_jwt(client, fake):
    c = mk_customer(client)
    assert fake.tables["customers"][0]["owner_id"] == A
    assert client.get(f"/api/v1/customers/{c['id']}", headers=hdr()).json()["full_name"] == "דנה כהן"
    r = client.patch(f"/api/v1/customers/{c['id']}", json={"email": "d@example.com", "phone": "03-555-1234"}, headers=hdr())
    assert r.json()["email"] == "d@example.com"
    assert client.patch(f"/api/v1/customers/{c['id']}", json={"email": None}, headers=hdr()).json()["email"] is None
    assert len(client.get("/api/v1/customers", headers=hdr()).json()["items"]) == 1


def test_owner_isolation(client):
    c = mk_customer(client)
    w = mk_wo(client, c["id"])
    for path in (f"/api/v1/customers/{c['id']}", f"/api/v1/work-orders/{w['id']}"):
        err(client.get(path, headers=hdr(B)), 404, "not_found")
        err(client.patch(path, json={"phone": "03-555-1234"} if "cust" in path else {"title": "x"}, headers=hdr(B)), 404, "not_found")
    assert client.get("/api/v1/customers", headers=hdr(B)).json()["items"] == []
    assert client.get("/api/v1/work-orders", headers=hdr(B)).json()["items"] == []
    err(client.post("/api/v1/work-orders", json={"customer_id": c["id"], "title": "x"}, headers=hdr(B)), 422, "invalid_reference")


def test_customer_without_profile_is_422(client, fake):
    fake.tables["profiles"].clear()
    err(client.post("/api/v1/customers", json=CUST, headers=hdr()), 422, "invalid_reference")


def test_owner_id_injection_rejected(client, fake):
    err(client.post("/api/v1/customers", json={**CUST, "owner_id": B}, headers=hdr()), 422, "validation_error")
    c = mk_customer(client)
    err(client.patch(f"/api/v1/customers/{c['id']}", json={"owner_id": B}, headers=hdr()), 422, "validation_error")
    err(client.post("/api/v1/work-orders", json={"customer_id": c["id"], "title": "t", "owner_id": B, "status": "closed"}, headers=hdr()), 422, "validation_error")


@pytest.mark.parametrize("over", [
    {"full_name": ""}, {"full_name": "   "}, {"full_name": "א" * 121}, {"phone": "abc"}, {"phone": "1"}, {"phone": "0" * 31},
    {"email": "not-an-email"}, {"email": "a@b"}, {"email": "<a@b.c>"}, {"address": ""}, {"address": "x" * 301},
    {"full_name": "a\x00b"}, {"full_name": "שורה\nחדשה"}, {"extra": 1}, {"full_name": None}, {"full_name": 5},
])
def test_customer_validation(client, over):
    err(client.post("/api/v1/customers", json={**CUST, **over}, headers=hdr()), 422, "validation_error")


def test_validation_does_not_echo_input(client):
    r = client.post("/api/v1/customers", json={**CUST, "phone": "SECRET-CUSTOMER-DATA"}, headers=hdr())
    assert "SECRET-CUSTOMER-DATA" not in r.text


def test_hebrew_trim_and_html_stored_as_data(client):
    c = mk_customer(client, full_name="  <b>דנה</b>  ")
    assert c["full_name"] == "<b>דנה</b>"  # stored verbatim; the frontend must render it as text


def test_empty_and_malformed_bodies(client):
    err(client.post("/api/v1/customers", json={}, headers=hdr()), 422, "validation_error")
    err(client.post("/api/v1/customers", content=b"{bad", headers={**hdr(), "Content-Type": "application/json"}), 422, "validation_error")
    c = mk_customer(client)
    err(client.patch(f"/api/v1/customers/{c['id']}", json={}, headers=hdr()), 422, "validation_error")


def test_phone_in_unique_form_accepted(client):
    mk_customer(client, phone="+972 50-123-4567")


# filter injection
@pytest.mark.parametrize("bad", ["x", "1;drop", "*", "00000000-0000-0000-0000-000000000000,owner_id.neq.1", "eq.1&select=*"])
def test_path_id_must_be_uuid(client, fake, bad):
    n = len(fake.log)
    r = client.get(f"/api/v1/customers/{bad}", headers=hdr())
    assert r.status_code in (404, 422)
    assert len(fake.log) == n  # nothing reached the database


@pytest.mark.parametrize("bad", ["open,id.neq.1", "in.(open)", "*", "open&owner_id=eq.x", "OPEN", ""])
def test_status_filter_injection(client, fake, bad):
    n = len(fake.log)
    err(client.get("/api/v1/work-orders", params={"status": bad}, headers=hdr()), 422, "validation_error")
    assert len(fake.log) == n


def test_only_eq_filters_with_uuid_or_enum_reach_the_db(client, fake):
    c = mk_customer(client)
    mk_wo(client, c["id"])
    client.get("/api/v1/work-orders", params={"status": "draft"}, headers=hdr())
    for _, _, params, _, _ in fake.log:
        for k, v in params.items():
            if k not in ("order", "limit", "offset"):
                assert v.startswith("eq.")


# work orders
def test_work_order_create_list_filter_pagination(client):
    c = mk_customer(client)
    for i in range(3):
        mk_wo(client, c["id"], title=f"עבודה {i}", description="שורה 1\nשורה 2")
    r = client.get("/api/v1/work-orders", params={"limit": 2}, headers=hdr()).json()
    assert len(r["items"]) == 2 and r["limit"] == 2
    assert len(client.get("/api/v1/work-orders", params={"limit": 2, "offset": 2}, headers=hdr()).json()["items"]) == 1
    assert client.get("/api/v1/work-orders", params={"status": "open"}, headers=hdr()).json()["items"] == []
    assert len(client.get("/api/v1/work-orders", params={"status": "draft"}, headers=hdr()).json()["items"]) == 3
    for q in ({"limit": 101}, {"limit": 0}, {"offset": -1}, {"limit": "x"}):
        err(client.get("/api/v1/work-orders", params=q, headers=hdr()), 422, "validation_error")


@pytest.mark.parametrize("over", [{"title": ""}, {"title": "x" * 201}, {"description": "x" * 5001}, {"customer_id": "nope"}, {"status": "open"}])
def test_work_order_validation(client, over):
    c = mk_customer(client)
    r = client.post("/api/v1/work-orders", json={"customer_id": c["id"], "title": "t", **over}, headers=hdr())
    err(r, 422, "validation_error")


def wo(client):
    return mk_wo(client, mk_customer(client)["id"])


def status_of(client, w, to, who=A):
    return client.patch(f"/api/v1/work-orders/{w['id']}", json={"status": to}, headers=hdr(who))


def test_transitions(client):
    from app.models.work_order import TRANSITIONS, WorkOrderStatus as S
    assert all(S.completed not in t for t in TRANSITIONS.values())
    assert [s for s, t in TRANSITIONS.items() if S.closed in t] == [S.completed]
    w = wo(client)
    err(status_of(client, w, "in_progress"), 409, "invalid_transition")  # draft -> open only
    err(status_of(client, w, "completed"), 409, "invalid_transition")
    err(status_of(client, w, "closed"), 409, "invalid_transition")
    r = status_of(client, w, "open")
    assert r.json()["status"] == "open" and r.json()["opened_at"]
    assert status_of(client, w, "awaiting_customer_approval").status_code == 200  # approval status is independent
    assert status_of(client, w, "in_progress").status_code == 200
    err(status_of(client, w, "draft"), 409, "invalid_transition")
    err(status_of(client, w, "completed"), 409, "invalid_transition")
    err(status_of(client, w, "closed"), 409, "invalid_transition")
    err(status_of(client, w, "bogus"), 422, "validation_error")
    assert status_of(client, w, "in_progress").status_code == 200  # same status: no-op


def test_closed_only_from_completed_and_completed_is_final_but_for_close(client, fake):
    w = wo(client)
    fake.tables["work_orders"][0]["status"] = "completed"
    err(status_of(client, w, "in_progress"), 409, "invalid_transition")
    assert status_of(client, w, "closed").json()["status"] == "closed"
    err(status_of(client, w, "open"), 409, "invalid_transition")


def test_patch_other_fields_and_empty(client):
    w = wo(client)
    r = client.patch(f"/api/v1/work-orders/{w['id']}", json={"title": "חדש", "description": None}, headers=hdr())
    assert r.json()["title"] == "חדש"
    err(client.patch(f"/api/v1/work-orders/{w['id']}", json={"customer_id": str(uuid.uuid4())}, headers=hdr()), 422, "validation_error")
    err(client.patch(f"/api/v1/work-orders/{w['id']}", json={"title": None}, headers=hdr()), 422, "validation_error")


def test_status_race_returns_409_and_does_not_write(client, fake):
    w = wo(client)

    def concurrent(table, params):  # another request moves the job after we read it
        fake.before_patch = None
        fake.tables["work_orders"][0]["status"] = "open"

    fake.before_patch = concurrent
    r = status_of(client, w, "open")  # we validated draft -> open
    err(r, 409, "status_changed")
    patch = [e for e in fake.log if e[0] == "PATCH"][-1]
    assert patch[2]["status"] == "eq.draft" and patch[2]["id"] == f"eq.{w['id']}"
    assert fake.tables["work_orders"][0]["status"] == "open"


def test_user_client_headers(client, fake):
    tok = hdr()["Authorization"]
    client.get("/api/v1/customers", headers={"Authorization": tok})
    h = fake.log[-1][4]
    assert h["apikey"] == "pub-key-for-tests" and h["authorization"] == tok


def test_work_order_404_unknown_id(client):
    err(client.get(f"/api/v1/work-orders/{uuid.uuid4()}", headers=hdr()), 404, "not_found")
