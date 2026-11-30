import json
import re
import uuid

import pytest

from tests.conftest import A, B, SECRET_VALUE, hdr
from tests.fake_supabase import PUB
from tests.helpers import API, PDF, PNG, mk, open_wo, post, submit
from tests.test_auth import err

EV = {"event_type": "new_finding", "description": "נמצא נזילה <script>x</script>", "source_type": "professional_confirmed"}


# ---- events ----
def test_event_create_list_chronological_author_from_jwt(client, fake):
    w = open_wo(client)
    for i in range(3):
        r = post(client, f"/work-orders/{w['id']}/events", {**EV, "description": f"אירוע {i}"})
        assert r.status_code == 201 and r.json()["created_by"] == A and r.json()["visibility"] == "customer"
    items = client.get(f"{API}/work-orders/{w['id']}/events", headers=hdr()).json()["items"]
    assert [e["description"] for e in items] == ["אירוע 0", "אירוע 1", "אירוע 2"]
    page = client.get(f"{API}/work-orders/{w['id']}/events", params={"limit": 2, "offset": 2}, headers=hdr()).json()
    assert [e["description"] for e in page["items"]] == ["אירוע 2"]
    assert fake.tables["work_events"][0]["owner_id"] == A


def test_event_html_hebrew_stored_verbatim(client):
    w = open_wo(client)
    assert post(client, f"/work-orders/{w['id']}/events", EV).json()["description"] == EV["description"]


@pytest.mark.parametrize("over", [
    {"event_type": "approval"}, {"source_type": "customer_approved"}, {"visibility": "internal"},
    {"event_type": "correction"}, {"corrects_event_id": str(uuid.uuid4())}, {"owner_id": B}, {"created_by": B},
    {"source_reference": "permission 123"}, {"source_reference": "Permission x"}, {"description": ""}, {"description": "  "},
    {"event_type": "nope"}, {"source_type": "nope"}, {"visibility": "public"},
])
def test_event_rules(client, over):
    w = open_wo(client)
    err(post(client, f"/work-orders/{w['id']}/events", {**EV, **over}), 422, "validation_error")


def test_event_system_internal_allowed_and_correction_same_wo(client):
    w = open_wo(client)
    r = post(client, f"/work-orders/{w['id']}/events", {**EV, "event_type": "system", "visibility": "internal"})
    assert r.status_code == 201 and r.json()["visibility"] == "internal"
    first = post(client, f"/work-orders/{w['id']}/events", EV).json()
    r = post(client, f"/work-orders/{w['id']}/events", {**EV, "event_type": "correction", "corrects_event_id": first["id"]})
    assert r.status_code == 201 and r.json()["corrects_event_id"] == first["id"]


def test_event_correction_must_be_same_work_order_and_owner(client):
    w1, w2 = open_wo(client), open_wo(client)
    other = open_wo(client, B)
    e2 = post(client, f"/work-orders/{w2['id']}/events", EV).json()
    eb = post(client, f"/work-orders/{other['id']}/events", EV, B).json()
    for bad in (e2["id"], eb["id"], str(uuid.uuid4())):
        err(post(client, f"/work-orders/{w1['id']}/events", {**EV, "event_type": "correction", "corrects_event_id": bad}), 422, "invalid_reference")


def test_events_cross_owner_404(client):
    w = open_wo(client)
    err(client.get(f"{API}/work-orders/{w['id']}/events", headers=hdr(B)), 404, "not_found")
    err(post(client, f"/work-orders/{w['id']}/events", EV, B), 404, "not_found")
    err(client.get(f"{API}/work-orders/{w['id']}/events", params={"limit": 0}, headers=hdr()), 422, "validation_error")


# ---- attachments ----
def up(client, w, content=PNG, name="תמונה.png", ctype="image/png", who=A, **data):
    return client.post(f"{API}/work-orders/{w['id']}/attachments", files={"file": (name, content, ctype)}, data=data, headers=hdr(who))


def test_upload_ok_type_from_bytes_path_from_ids(client, fake):
    w = open_wo(client)
    r = up(client, w, PDF, name="../../etc/<b>passwd</b>.png", ctype="image/png")  # lies about type and name
    assert r.status_code == 201, r.text
    row = r.json()
    assert row["file_type"] == "application/pdf"
    assert re.fullmatch(rf"{A}/{w['id']}/[0-9a-f-]{{36}}\.pdf", row["storage_path"])
    assert "passwd" not in row["storage_path"] and "/" not in row["file_name"] and "<" not in row["file_name"]
    assert fake.objects[row["storage_path"]][1] == "application/pdf"
    up_req = next(e for e in fake.log if "/storage/v1/object/work-files" in e[1] and e[0] == "POST")
    assert up_req[4]["x-upsert"] == "false" and up_req[4]["apikey"] == PUB and up_req[4]["authorization"].startswith("Bearer ")
    assert SECRET_VALUE not in json.dumps(fake.log, default=str)


@pytest.mark.parametrize("name,expect", [("תמונה.png", "תמונה.png"), ("..\\..\\x.png", "x.png"), ("..", "file"),
                                         ("a<b>.png", "a_b_.png"), ("x" * 500 + ".png", None)])
def test_file_name_is_sanitized_metadata_only(client, name, expect):
    w = open_wo(client)
    r = up(client, w, name=name)
    assert r.status_code == 201, r.text
    if expect:
        assert r.json()["file_name"] == expect
    assert len(r.json()["file_name"]) <= 120
    assert re.fullmatch(rf"{A}/{w['id']}/[0-9a-f-]{{36}}\.png", r.json()["storage_path"])


@pytest.mark.parametrize("content,ctype", [
    (b"MZ\x90\x00" + b"x" * 50, "image/png"),  # exe labelled as png
    (b"<html><script>alert(1)</script>", "image/jpeg"), (b"plain text", "application/pdf"), (b"", "image/png"),
    (b"GIF89a" + b"x" * 20, "image/gif"), (b"\x00" * 40, "audio/mpeg"),
])
def test_upload_rejects_by_content_not_declared_type(client, fake, content, ctype):
    w = open_wo(client)
    err(up(client, w, content, ctype=ctype), 415, "unsupported_file_type")
    assert not fake.objects and not fake.tables["attachments"]


@pytest.mark.parametrize("content,mime", [
    (b"\xff\xd8\xff\xe0" + b"x" * 20, "image/jpeg"), (b"RIFF\x00\x00\x00\x00WEBPVP8 ", "image/webp"), (b"RIFF\x00\x00\x00\x00WAVEfmt ", "audio/wav"),
    (b"OggS\x00" + b"x" * 20, "audio/ogg"), (b"\x1aE\xdf\xa3" + b"x" * 20, "audio/webm"), (b"\x00\x00\x00\x18ftypM4A ", "audio/mp4"),
    (b"ID3\x04" + b"x" * 20, "audio/mpeg"), (b"\xff\xfb\x90\x00" + b"x" * 20, "audio/mpeg"),
])
def test_all_allowlisted_types_detected(client, content, mime):
    w = open_wo(client)
    assert up(client, w, content, ctype="application/octet-stream").json()["file_type"] == mime


LIMIT = 1024 * 1024  # the configured upload limit in these tests (25MB in production): same code path, 25x less data


def test_oversized_upload_rejected_before_storage(make_client, fake):
    client = make_client(max_upload_bytes=LIMIT)
    w = open_wo(client)
    err(up(client, w, PNG + b"\x00" * LIMIT), 413, "payload_too_large")
    assert not fake.objects and not [e for e in fake.log if "storage" in e[1]] and not fake.tables["attachments"]


def test_upload_exactly_at_limit_ok_one_byte_over_rejected(make_client, fake):
    client = make_client(max_upload_bytes=LIMIT)
    w = open_wo(client)
    assert up(client, w, PNG + b"\x00" * (LIMIT - len(PNG))).status_code == 201
    err(up(client, w, PNG + b"\x00" * (LIMIT - len(PNG) + 1)), 413, "payload_too_large")  # one byte over, under the request limit
    assert len(fake.objects) == 1


def test_default_upload_limit_is_25mb():
    from app.core.config import Settings
    assert Settings(supabase_url="https://x.test", publishable_key="k").max_upload_bytes == 25 * 1024 * 1024


def test_upload_limit_is_enforced_without_content_length(make_client, fake):
    client = make_client(max_upload_bytes=LIMIT)
    w = open_wo(client)
    boundary = "b0undary"
    head = f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="a.png"\r\nContent-Type: image/png\r\n\r\n'.encode()

    def body():  # chunked: no Content-Length, so the limit must trip while streaming
        yield head + PNG
        for _ in range(3):
            yield b"\x00" * LIMIT
        yield f"\r\n--{boundary}--\r\n".encode()

    r = client.post(f"{API}/work-orders/{w['id']}/attachments", content=body(),
                    headers={**hdr(), "Content-Type": f"multipart/form-data; boundary={boundary}"})
    err(r, 413, "payload_too_large")
    assert not fake.objects


def test_json_body_limit(client):
    err(client.post(f"{API}/customers", content=b"x" * 2_000_000, headers={**hdr(), "Content-Type": "application/json"}), 413, "payload_too_large")


def test_upload_event_link_and_cross_ids(client):
    w1, w2 = open_wo(client), open_wo(client)
    ev1 = post(client, f"/work-orders/{w1['id']}/events", EV).json()
    ev2 = post(client, f"/work-orders/{w2['id']}/events", EV).json()
    assert up(client, w1, event_id=ev1["id"]).json()["event_id"] == ev1["id"]
    err(up(client, w1, event_id=ev2["id"]), 422, "invalid_reference")
    err(up(client, w1, event_id="nope"), 422, "validation_error")
    err(up(client, w1, who=B), 404, "not_found")


def test_upload_row_failure_reports_and_logs_orphan(client, fake, caplog):
    w = open_wo(client)
    fake.fail, fake.fail_table = (500, "XX000"), "attachments"
    err(up(client, w), 500, "attachment_incomplete")
    assert len(fake.objects) == 1  # objects cannot be deleted by design
    assert list(fake.objects)[0] in caplog.text and "secret-detail" not in caplog.text


def test_upload_storage_failure_no_row(client, fake):
    w = open_wo(client)
    fake.fail_storage = (403, "")
    assert up(client, w).status_code == 403
    assert not fake.tables["attachments"]
    fake.fail_storage = (500, "")
    assert up(client, w).status_code == 502


def test_signed_url_user_jwt_short_no_store(client, fake):
    w = open_wo(client)
    att = up(client, w).json()
    r = client.get(f"{API}/attachments/{att['id']}/url", headers=hdr())
    assert r.status_code == 200 and 60 <= r.json()["expires_in"] <= 300
    assert r.json()["url"].startswith("https://proj.supabase.test/storage/v1/object/sign/work-files/")
    assert fake.signed[-1][1] == r.json()["expires_in"] and fake.signed[-1][2] == "user"
    assert r.headers["cache-control"] == "no-store" and r.headers["referrer-policy"] == "no-referrer"
    err(client.get(f"{API}/attachments/{att['id']}/url", headers=hdr(B)), 404, "not_found")
    err(client.get(f"{API}/attachments/{uuid.uuid4()}/url", headers=hdr()), 404, "not_found")
    err(client.get(f"{API}/attachments/xyz/url", headers=hdr()), 422, "validation_error")


# ---- money ----
@pytest.mark.parametrize("raw,ok", [
    ('"1000.50"', "1000.50"), ("1000.5", "1000.50"), ("1000", "1000.00"), ('"0"', "0.00"), ("0.1", "0.10"), ('"9999999999.99"', "9999999999.99"),
    ("-1", None), ('"-1"', None), ("-0.0", None), ('"1e3"', None), ("1e3", None), ("1E2", None), ("NaN", None), ("Infinity", None), ("-Infinity", None),
    ('"NaN"', None), ('"Infinity"', None), ("1.234", None), ('"1.234"', None), ("1.2000", None), ("99999999999", None), ('"99999999999"', None),
    ("true", None), ("null", None), ('""', None), ('"abc"', None), ('" 5"', None), ('"5 "', None), ("[]", None), ("{}", None),
    ("1" + "0" * 5000, None),
])
def test_agreement_amount_parsing(client, fake, raw, ok):
    w = open_wo(client)
    r = client.post(f"{API}/work-orders/{w['id']}/agreements", content=f'{{"total_amount": {raw}, "terms": "t"}}'.encode(),
                    headers={**hdr(), "Content-Type": "application/json"})
    if ok is None:
        assert r.status_code in (400, 422), r.text
        assert not fake.tables["work_agreements"]
    else:
        assert r.status_code == 201 and r.json()["total_amount"] == ok, r.text
        sent = [e for e in fake.log if e[1] == "work_agreements" and e[0] == "POST"][-1][3]
        assert isinstance(sent["total_amount"], str)  # never a float on the wire


def test_amounts_are_exact_in_sums(client):
    w = open_wo(client)
    for amt in ("0.1", "0.2"):
        submit(client, "changes", mk(client, w, "changes", additional_amount=amt))
    s = client.get(f"{API}/work-orders/{w['id']}/summary", headers=hdr()).json()
    assert s["pending_total"] == "0.30"  # 0.1 + 0.2, not 0.30000000000000004


def test_permission_maximum_must_be_positive(client):
    w = open_wo(client)
    for bad in ("0", "0.00", "-5"):
        err(post(client, f"/work-orders/{w['id']}/permissions", {"maximum_amount": bad, "permitted_scope": "x"}), 422, "validation_error")
    naive = {"maximum_amount": "5", "permitted_scope": "x", "valid_until": "2030-01-01T00:00:00"}
    err(post(client, f"/work-orders/{w['id']}/permissions", naive), 422, "validation_error")
    assert post(client, f"/work-orders/{w['id']}/permissions", {**naive, "valid_until": "2030-01-01T00:00:00+02:00"}).status_code == 201


def test_change_defaults_and_validation(client):
    w = open_wo(client)
    r = post(client, f"/work-orders/{w['id']}/changes", {"description": "x"})
    assert r.status_code == 201 and r.json()["additional_amount"] == "0.00" and r.json()["status"] == "draft" and r.json()["version"] == 1
    for bad in ({"description": ""}, {"description": "x", "status": "approved"}, {"description": "x", "version": 5}, {"description": "x", "owner_id": B}):
        err(post(client, f"/work-orders/{w['id']}/changes", bad), 422, "validation_error")


# ---- lifecycle ----
def test_agreement_versions_submit_withdraw(client, fake):
    w = open_wo(client)
    a1, a2 = mk(client, w, "agreements"), mk(client, w, "agreements", total_amount="1200")
    assert (a1["version"], a2["version"]) == (1, 2) and a1["status"] == "draft"
    assert [a["version"] for a in client.get(f"{API}/work-orders/{w['id']}/agreements", headers=hdr()).json()["items"]] == [2, 1]
    err(post(client, f"/agreements/{a1['id']}/withdraw"), 409, "invalid_state")  # only pending can be withdrawn
    err(post(client, f"/agreements/{a1['id']}/submit", {"version": 9}), 409, "status_changed")  # stale version
    err(post(client, f"/agreements/{a1['id']}/submit", {"version": 1}, B), 404, "not_found")
    err(post(client, f"/agreements/{a1['id']}/submit", {}), 422, "validation_error")
    err(post(client, f"/agreements/{a1['id']}/submit", {"version": 1, "status": "approved"}), 422, "validation_error")
    assert post(client, f"/agreements/{a1['id']}/submit", {"version": 1}).json()["status"] == "pending"
    err(post(client, f"/agreements/{a1['id']}/submit", {"version": 1}), 409, "invalid_state")  # double submit
    assert post(client, f"/agreements/{a1['id']}/withdraw").json()["status"] == "superseded"
    err(post(client, f"/agreements/{a1['id']}/withdraw"), 409, "invalid_state")
    assert [r["action"] for r in fake.tables["audit_log"]] == ["agreement_submitted", "agreement_withdrawn"]


def test_submit_is_conditional_on_status_and_version(client, fake):
    w = open_wo(client)
    p = mk(client, w, "permissions")
    seen = []
    fake.before_patch = lambda t, params: (seen.append(params), fake.tables["permissions"][0].update(version=2))
    err(post(client, f"/permissions/{p['id']}/submit", {"version": 1}), 409, "status_changed")
    assert seen[0]["status"] == "eq.draft" and seen[0]["version"] == "eq.1"
    assert fake.tables["permissions"][0]["status"] == "draft"


def test_permission_revoke(client):
    w = open_wo(client)
    p = mk(client, w, "permissions")
    submit(client, "permissions", p)
    assert post(client, f"/permissions/{p['id']}/revoke").json()["status"] == "revoked"
    err(post(client, f"/permissions/{p['id']}/revoke"), 409, "invalid_state")
    err(post(client, f"/permissions/{uuid.uuid4()}/revoke"), 404, "not_found")
    p2 = mk(client, w, "permissions")
    err(post(client, f"/permissions/{p2['id']}/revoke", who=B), 404, "not_found")


def test_change_patch_makes_new_version_and_returns_to_draft(client):
    w = open_wo(client)
    c = submit(client, "changes", mk(client, w, "changes"))
    r = client.patch(f"{API}/changes/{c['id']}", json={"additional_amount": "150.25"}, headers=hdr())
    assert r.status_code == 200 and (r.json()["version"], r.json()["status"], r.json()["additional_amount"]) == (2, "draft", "150.25")
    assert client.patch(f"{API}/changes/{c['id']}", json={"additional_time": "יומיים"}, headers=hdr()).json()["version"] == 3
    for bad in ({}, {"status": "approved"}, {"version": 1}, {"additional_amount": "NaN"}, {"description": None}, {"additional_amount": -1}):
        err(client.patch(f"{API}/changes/{c['id']}", json=bad, headers=hdr()), 422, "validation_error")
    err(client.patch(f"{API}/changes/{c['id']}", json={"description": "x"}, headers=hdr(B)), 404, "not_found")


def test_summary_empty_and_cross_owner(client):
    w = open_wo(client)
    s = client.get(f"{API}/work-orders/{w['id']}/summary", headers=hdr()).json()
    assert s == {"agreed_total": "0.00", "pending_total": "0.00", "permissions": []}
    err(client.get(f"{API}/work-orders/{w['id']}/summary", headers=hdr(B)), 404, "not_found")
