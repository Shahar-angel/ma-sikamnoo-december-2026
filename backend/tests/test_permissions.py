import pathlib
import re
import uuid

import pytest

from tests.conftest import A, B, SECRET_VALUE, hdr
from tests.helpers import API, decide, link, mk, open_wo, post, submit, view
from tests.test_auth import err


def approved_permission(client, w, amount="300.00", **over):
    p = submit(client, "permissions", mk(client, w, "permissions", maximum_amount=amount, **over))
    tok = link(client, w)
    item = next(i for i in view(client, tok)["permissions"] if i["id"] == p["id"])
    assert decide(client, tok, "permission", item).status_code == 200
    return p, tok


def apply(client, change, perm, who=A, **over):
    body = {"permission_id": perm["id"], "version": change["version"], "scope_confirmed": True, **over}
    return post(client, f"/changes/{change['id']}/apply-permission", body, who)


def summary(client, w):
    return client.get(f"{API}/work-orders/{w['id']}/summary", headers=hdr()).json()


def test_apply_within_cap_then_cumulative_cap(client, fake):
    w = open_wo(client)
    p, _ = approved_permission(client, w)
    c1 = mk(client, w, "changes", additional_amount="100.00")
    assert apply(client, c1, p).json() == {"applied": True}
    ch = fake.tables["change_requests"][0]
    assert ch["status"] == "pre_approved" and ch["covered_by_permission_id"] == p["id"]
    s = summary(client, w)
    assert s["agreed_total"] == "100.00" and s["permissions"][0]["used"] == "100.00" and s["permissions"][0]["remaining"] == "200.00"
    events = len(fake.tables["work_events"])
    c2 = mk(client, w, "changes", additional_amount="250.00")  # 100 + 250 > 300
    before = [dict(r) for r in fake.tables["change_requests"]]
    assert apply(client, c2, p).json() == {"applied": False}
    assert [dict(r) for r in fake.tables["change_requests"]] == before  # nothing changed
    assert len(fake.tables["work_events"]) == events
    assert summary(client, w)["permissions"][0]["remaining"] == "200.00"
    c3 = mk(client, w, "changes", additional_amount="200.00")  # exactly up to the cap
    assert apply(client, c3, p).json() == {"applied": True}
    assert summary(client, w)["permissions"][0]["remaining"] == "0.00"
    acts = [x["action"] for x in fake.tables["audit_log"] if x["action"].startswith("permission_")]
    assert acts == ["permission_submitted", "permission_applied", "permission_refused", "permission_applied"]


def test_apply_false_for_unapproved_revoked_or_expired(client, fake):
    w = open_wo(client)
    draft = mk(client, w, "permissions")
    c = mk(client, w, "changes")
    assert apply(client, c, draft).json() == {"applied": False}  # never approved
    p, _ = approved_permission(client, w)
    post(client, f"/permissions/{p['id']}/revoke")
    assert apply(client, c, p).json() == {"applied": False}
    p2, _ = approved_permission(client, w, valid_until="2020-01-01T00:00:00+00:00")
    assert apply(client, c, p2).json() == {"applied": False}
    assert fake.tables["change_requests"][0]["status"] == "draft" and not [e for e in fake.tables["work_events"] if e["event_type"] == "change"]


def test_scope_confirmed_must_be_literally_true(client, fake):
    w = open_wo(client)
    p, _ = approved_permission(client, w)
    c = mk(client, w, "changes")
    n = len(fake.log)
    for bad in (False, None, 1, "true", "yes", 0):
        err(apply(client, c, p, scope_confirmed=bad), 422, "validation_error")
    err(post(client, f"/changes/{c['id']}/apply-permission", {"permission_id": p["id"], "version": 1}), 422, "validation_error")
    err(apply(client, c, p, owner_id=A), 422, "validation_error")
    assert not [e for e in fake.log[n:] if e[1].startswith("rpc/")]


def test_apply_cross_owner_cross_work_order_stale_and_decided(client, fake):
    w, w2 = open_wo(client), open_wo(client)
    p, _ = approved_permission(client, w)
    p2, _ = approved_permission(client, w2)
    c = mk(client, w, "changes")
    wb = open_wo(client, B)
    cb = mk(client, wb, "changes", who=B)
    n = len(fake.log)
    err(apply(client, c, p, who=B), 404, "not_found")  # B cannot see A's rows
    err(apply(client, cb, p), 404, "not_found")  # A cannot see B's change
    err(apply(client, c, {"id": str(uuid.uuid4())}), 404, "not_found")
    err(apply(client, c, p2), 422, "invalid_reference")  # permission of another work order
    err(apply(client, c, p, version=9), 409, "stale_version")
    assert not [e for e in fake.log[n:] if e[1].startswith("rpc/")]  # none of these reached the service role
    assert apply(client, c, p).json() == {"applied": True}
    err(apply(client, c, p), 409, "stale_version")  # already pre-approved: not applicable twice
    assert fake.tables["change_requests"][0]["status"] == "pre_approved"


def test_apply_database_conflict_is_409(client, fake):
    w = open_wo(client)
    p, _ = approved_permission(client, w)
    c = mk(client, w, "changes")
    fake.fail, fake.fail_table = (400, "P0001"), "rpc/apply_preapproved_change"
    err(apply(client, c, p), 409, "conflict")


def test_rpc_uses_secret_key_only_and_user_cannot_call_it(client, fake):
    w = open_wo(client)
    p, _ = approved_permission(client, w)
    c = mk(client, w, "changes")
    apply(client, c, p)
    rpc = [e for e in fake.log if e[1] == "rpc/apply_preapproved_change"]
    assert len(rpc) == 1 and rpc[0][4]["apikey"] == SECRET_VALUE and "authorization" not in rpc[0][4]
    assert rpc[0][3] == {"p_change_id": c["id"], "p_permission_id": p["id"], "p_version": 1}


def test_apply_without_secret_key_is_503_no_change(fake):
    from fastapi.testclient import TestClient
    from app.core.config import Settings
    from app.main import create_app
    from tests.fake_supabase import PUB, URL
    c = TestClient(create_app(Settings(supabase_url=URL, publishable_key=PUB), fake.transport()), raise_server_exceptions=False)
    with c:
        w = open_wo(c)
        p = mk(c, w, "permissions")
        ch = mk(c, w, "changes")
        err(apply(c, ch, p), 503, "service_unavailable")
        assert fake.tables["change_requests"][0]["status"] == "draft"


def test_service_role_call_sites_are_confined():
    root = pathlib.Path(__file__).parents[1] / "app"
    users = {p.relative_to(root).as_posix() for p in root.rglob("*.py") if ".service(" in p.read_text(encoding="utf-8")}
    assert users == {"services/portal.py", "services/permissions.py", "services/audit.py", "services/reminders.py", "services/calendar_sync.py", "services/quota.py", "services/purge.py", "services/push.py"}
    assert not [p for p in root.rglob("*.py") if re.search(r"secret_key", p.read_text(encoding="utf-8")) and p.name not in ("config.py", "supabase.py")]
