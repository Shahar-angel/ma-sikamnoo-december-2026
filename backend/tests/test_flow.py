"""The whole product flow through the API against the fake: professional and customer, totals and timeline at each
step, the refusal branch, and a second owner attacking every step."""
import uuid

from tests.conftest import A, B, hdr
from tests.helpers import API, decide, link, mk, post, ptok, submit, view
from tests.test_auth import err

C = str(uuid.uuid4())  # a professional who registers in this test; A is the attacker; B is another one
CUST = {"full_name": "דנה כהן", "phone": "050-123-4567", "address": "רחוב הרצל 1, תל אביב"}


def get(client, path, who=C, **kw):
    return client.get(API + path, headers=hdr(who), **kw)


def types(client, w):
    return [e["event_type"] for e in get(client, f"/work-orders/{w}/events").json()["items"]]


def totals(client, w, tok):
    s = get(client, f"/work-orders/{w}/summary").json()
    v = view(client, tok)
    assert s["agreed_total"] == v["agreed_total"]  # one function for both
    return s["agreed_total"], s["pending_total"]


def foreign_blocked(client, fake, ids):
    """The other owner (A) touches every id of C's job: always 404, never a write."""
    w = ids["wo"]
    writes = lambda: len([e for e in fake.log if e[0] != "GET"])
    before = writes()
    calls = [("GET", f"/customers/{ids['cust']}", None), ("GET", f"/work-orders/{w}", None), ("GET", f"/work-orders/{w}/events", None),
             ("GET", f"/work-orders/{w}/summary", None), ("GET", f"/work-orders/{w}/attachments", None),
             ("PATCH", f"/work-orders/{w}", {"status": "in_progress"}), ("POST", f"/work-orders/{w}/events", {"event_type": "new_finding", "description": "x", "source_type": "original"}),
             ("POST", f"/work-orders/{w}/agreements", {"total_amount": "1.00", "terms": "x"}), ("POST", f"/work-orders/{w}/changes", {"description": "x"}),
             ("POST", f"/work-orders/{w}/portal-link", None), ("DELETE", f"/work-orders/{w}/portal-link", None),
             ("POST", f"/work-orders/{w}/notifications", {"type": "portal_link"}), ("POST", f"/work-orders/{w}/complete", None),
             ("POST", f"/work-orders/{w}/completion-summary", {"text": "x"}), ("POST", f"/work-orders/{w}/ai/analyze", None),
             ("POST", f"/work-orders/{w}/ai/draft", {"kind": "message", "notes": "x"})]
    for kind, rows in (("agreements", "agreements"), ("changes", "changes")):
        for i in ids.get(kind, []):
            calls += [("POST", f"/{kind}/{i}/submit", {"version": 1}), ("POST", f"/{kind}/{i}/withdraw" if kind == "agreements" else f"/changes/{i}/cancel", None)]
            if kind == "changes":
                calls += [("PATCH", f"/changes/{i}", {"description": "x"}), ("POST", f"/work-orders/{w}/ai/check-permission", {"change_id": i})]
    for task in ids.get("tasks", []):
        calls += [("POST", f"/ai/tasks/{task}/confirm", None), ("POST", f"/ai/tasks/{task}/dismiss", None)]
    for method, path, body in calls:
        r = client.request(method, API + path, json=body, headers=hdr(A))
        assert r.status_code == 404, (method, path, r.status_code, r.text)
    assert writes() == before
    tok = ids.get("token")
    if tok:  # another job's token cannot decide on this job's records
        for kind, key, item in (("agreement", "agreements", None), ("change_request", "changes", None)):
            for i in ids.get(key, []):
                body = {"type": kind, "id": i, "version": 1, "decision": "approved", "view_hash": "0" * 64}
                other = client.post(f"{API}/portal/decisions", json=body, headers=ptok(ids["other_token"]))
                assert other.status_code == 404


def test_full_flow_professional_and_customer(make_client, fake):
    client = make_client(rate_limit_per_minute=100_000)  # the many attacker calls would trip the per-user limit
    # register and set up
    r = client.put(f"{API}/profile", json={"full_name": "ישראל ישראלי", "business_name": "אינסטלציה"}, headers=hdr(C))
    assert r.status_code == 200
    cust = client.post(f"{API}/customers", json=CUST, headers=hdr(C)).json()
    wo = client.post(f"{API}/work-orders", json={"customer_id": cust["id"], "title": "נזילה בכיור", "address": "הרצל 1"}, headers=hdr(C)).json()
    w = wo["id"]
    ids = {"wo": w, "cust": cust["id"], "agreements": [], "changes": [], "tasks": []}
    foreign_blocked(client, fake, ids)
    assert client.patch(f"{API}/work-orders/{w}", json={"status": "open"}, headers=hdr(C)).json()["status"] == "open"
    err(post(client, f"/work-orders/{w}/portal-link", who=A), 404, "not_found")

    # diagnosis
    ev = client.post(f"{API}/work-orders/{w}/events", headers=hdr(C), json={
        "event_type": "initial_diagnosis", "description": "צנרת ישנה בכיור", "source_type": "original"})
    assert ev.status_code == 201 and types(client, w) == ["initial_diagnosis"]
    foreign_blocked(client, fake, ids)

    # agreement: submit, portal link, the customer approves
    ag = submit(client, "agreements", mk(client, {"id": w}, "agreements", C), C)
    ids["agreements"].append(ag["id"])
    tok = link(client, {"id": w}, C)
    ids["token"] = tok
    other = client.post(f"{API}/work-orders/{w}/portal-link", headers=hdr(C))  # a second link; the first still works
    assert client.get(f"{API}/portal", headers=ptok(tok)).status_code == 200
    tok = other.json()["url"].split("#")[1]
    ids["token"] = tok
    ow = client.post(f"{API}/customers", json=CUST, headers=hdr(A)).json()  # the attacker's own job and link
    owo = client.post(f"{API}/work-orders", json={"customer_id": ow["id"], "title": "שלי"}, headers=hdr(A)).json()
    client.patch(f"{API}/work-orders/{owo['id']}", json={"status": "open"}, headers=hdr(A))
    ids["other_token"] = link(client, owo, A)
    v = view(client, tok)
    assert v["agreed_total"] == "0.00" and v["agreements"][0]["awaiting_decision"] and v["work_order"]["title"] == "נזילה בכיור"
    foreign_blocked(client, fake, ids)
    assert decide(client, tok, "agreement", v["agreements"][0]).status_code == 200
    assert totals(client, w, tok) == ("1000.00", "0.00") and "approval" in types(client, w)

    # a change: AI check (mock, suggestion only), submit, the customer rejects
    c1 = mk(client, {"id": w}, "changes", C, description="החלפת ברז", additional_amount="150.00")
    ids["changes"].append(c1["id"])
    check = post(client, f"/work-orders/{w}/ai/check-permission", {"change_id": c1["id"]}, C).json()
    ids["tasks"].append(check["id"])
    assert check["result"]["engine"] == "mock" and check["result"]["data"]["suggestion"] == "outside_scope"
    assert get(client, f"/work-orders/{w}/changes").json()["items"][0]["status"] == "draft"  # a suggestion changes nothing
    assert post(client, f"/ai/tasks/{check['id']}/confirm", None, C).json()["status"] == "confirmed"
    submit(client, "changes", c1, C)
    foreign_blocked(client, fake, ids)
    v = view(client, tok)
    assert totals(client, w, tok) == ("1000.00", "150.00")
    assert decide(client, tok, "change_request", v["changes"][0], "rejected").status_code == 200
    assert totals(client, w, tok) == ("1000.00", "0.00") and view(client, tok)["changes"][0]["status"] == "rejected"
    err(post(client, f"/changes/{c1['id']}/cancel", None, C), 409, "invalid_state")  # decided: a new request is needed

    # a new change, approved
    c2 = submit(client, "changes", mk(client, {"id": w}, "changes", C, description="החלפת סיפון", additional_amount="80.50"), C)
    ids["changes"].append(c2["id"])
    err(post(client, f"/work-orders/{w}/complete", None, C), 409, "pending_requests")
    assert decide(client, tok, "change_request", [c for c in view(client, tok)["changes"] if c["id"] == c2["id"]][0]).status_code == 200
    assert totals(client, w, tok) == ("1080.50", "0.00")
    foreign_blocked(client, fake, ids)

    # complete, AI draft, the professional confirms the text, a manual-copy message
    done = post(client, f"/work-orders/{w}/complete", None, C)
    assert done.status_code == 200 and done.json()["status"] == "completed"
    draft = post(client, f"/work-orders/{w}/ai/draft", {"kind": "completion_summary"}, C).json()
    ids["tasks"].append(draft["id"])
    assert "1080.50" in draft["result"]["data"]["text"]
    s = post(client, f"/work-orders/{w}/completion-summary", {"text": "הושלם. סכום סופי 1080.50", "ai_task_id": draft["id"]}, C)
    assert s.status_code == 201
    note = post(client, f"/work-orders/{w}/notifications", {"type": "completion"}, C).json()
    assert note["status"] == "manual_copy" and note["destination"] == CUST["phone"]
    foreign_blocked(client, fake, ids)
    t = types(client, w)
    assert t[0] == "initial_diagnosis" and t.count("approval") == 3 and t[-1] == "completion_summary"
    assert [a["action"] for a in fake.tables["audit_log"] if a["owner_id"] == C].count("decision") == 3
    final = view(client, ptok_value(note))
    assert final["agreed_total"] == "1080.50" and final["events"][-1]["event_type"] == "completion_summary"
    assert totals(client, w, ptok_value(note)) == ("1080.50", "0.00")


def ptok_value(note):
    return note["url"].split("#")[1]


def test_refusal_branch_and_cross_owner(client, fake):
    client.put(f"{API}/profile", json={"full_name": "ישראל"}, headers=hdr(C))
    cust = client.post(f"{API}/customers", json=CUST, headers=hdr(C)).json()
    w = client.post(f"{API}/work-orders", json={"customer_id": cust["id"], "title": "עבודה"}, headers=hdr(C)).json()["id"]
    client.patch(f"{API}/work-orders/{w}", json={"status": "open"}, headers=hdr(C))
    ag = submit(client, "agreements", mk(client, {"id": w}, "agreements", C), C)
    tok = link(client, {"id": w}, C)
    v = view(client, tok)
    assert decide(client, tok, "agreement", v["agreements"][0], "rejected").status_code == 200
    assert totals(client, w, tok) == ("0.00", "0.00") and view(client, tok)["agreements"][0]["status"] == "rejected"
    err(decide(client, tok, "agreement", v["agreements"][0], "approved"), 409, "already_decided")  # a refusal is final
    assert not [t for t in fake.tables["approvals"] if t["decision"] == "approved"]
    # a new agreement version is needed; the refused one cannot be resubmitted
    err(post(client, f"/agreements/{ag['id']}/submit", {"version": ag["version"]}, C), 409, "invalid_state")
    ag2 = submit(client, "agreements", mk(client, {"id": w}, "agreements", C, total_amount="900.00"), C)
    assert ag2["version"] == 2
    assert decide(client, tok, "agreement", view(client, tok)["agreements"][1]).status_code == 200
    assert totals(client, w, tok) == ("900.00", "0.00")
    # the other owner can neither see nor decide, and a customer token cannot be used as a professional JWT
    err(post(client, f"/agreements/{ag2['id']}/withdraw", None, A), 404, "not_found")
    assert client.post(f"{API}/work-orders/{w}/complete", headers=ptok(tok)).status_code == 401
    assert client.get(f"{API}/work-orders/{w}", headers=ptok(tok)).status_code == 401
    assert post(client, f"/work-orders/{w}/complete", None, C).status_code == 200
