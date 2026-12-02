"""The round 5 (voice, simulated) story through the API only, with the demo's own sentences. Shared by the offline test (fake Supabase) and
the opt-in live test, so the live run repeats exactly what was verified offline. Times are relative ("מחר", "יום חמישי"), so it runs on
any day. `ok(response, status, step)` fails with the step name, never a body. Every proposal is confirmed, and the `prefill` it returns
is sent, unchanged, to the normal route: the routes are the authority and accept it."""
from datetime import datetime, timedelta, timezone

API = "/api/v1"
OPEN = 'דנה כהן, אפס חמש אפס… הרצל 10. נזילה מתחת לכיור. אבוא לאבחן מחר בעשר, מאה שקל ועוד מע"מ'
OPEN_NO_VISIT = "דנה כהן, אפס חמש אפס… הרצל 10. נזילה מתחת לכיור. אני כבר אצלה, בלי ביקור אבחון"
ESTIMATE = "אבחנתי. הסיפון סדוק. חלק מאה, עבודה מאתיים, ואם תהיה חריגה קטנה עד מאה"
PIPE, FAUCET = "הצינור היה סדוק, עוד חמישים", "צריך גם ברז, מאה חמישים"
FINISH = "סיימתי. החלפתי סיפון וצינור, בדקתי, אין נזילה"


def voice_story(c, a, b, ok):
    """a, b: auth headers of two different professionals. Needs VAT 18.00."""
    def z(d):
        return d.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")

    def task(path, text, step, who=a, status=201):
        return ok(c.post(API + path, json={"text": text}, headers=who), status, step)

    def confirm(t, step, body=None, status=200):
        return ok(c.post(f"{API}/ai/tasks/{t['id']}/confirm", json=body, headers=a), status, step)

    assert ok(c.get(f"{API}/settings/vat", headers=a), 200, "vat")["vat_rate"] == "18.00", "the story needs the VAT rate 18.00"

    # 1. the opening sentence: a new customer (nobody to match), a diagnosis visit tomorrow at 10:00, 100 + VAT
    t = task("/ai/propose-work-order", OPEN, "propose")
    d = t["result"]["data"]
    assert t["status"] == "completed" and t["result"]["engine"] == "mock", "propose"
    assert (d["customer_name"]["value"], d["address"]["value"], d["title"]["value"]) == ("דנה כהן", "הרצל 10", "נזילה מתחת לכיור"), "fields"
    assert d["customer_phone"]["value"] is None, "a phone that was not finished is not invented"
    assert d["customer_matches"] == [] and d["question"] == "לקוחה חדשה?", "new customer question"
    visit = d["diagnosis"]
    assert (visit["net_amount"], visit["add_vat"], visit["local"].endswith("10:00")) == ("100.00", True, True), "visit"
    pre = confirm(t, "confirm propose")["prefill"]
    assert pre["customer_name"] == "דנה כהן" and pre["address"] == "הרצל 10", "prefill"
    cust = ok(c.post(f"{API}/customers", json={"full_name": pre["customer_name"], "phone": "050-000-0001", "address": pre["address"]}, headers=a),
              201, "create customer")
    wo = ok(c.post(f"{API}/work-orders", json={"customer_id": cust["id"], "title": pre["title"], "description": pre["description"],
                                              "address": pre["address"]}, headers=a), 201, "create work order")["id"]
    ok(c.patch(f"{API}/work-orders/{wo}", json={"status": "open"}, headers=a), 200, "open")

    def w(path):
        return f"{API}/work-orders/{wo}{path}"

    ap = ok(c.post(w("/appointments"), json={k: visit[k] for k in ("kind", "starts_at", "net_amount", "add_vat")}, headers=a), 201, "visit from proposal")
    assert (ap["status"], ap["fee_total"]) == ("proposed", "118.00"), "100 + VAT"
    again = task("/ai/propose-work-order", OPEN, "propose again")["result"]["data"]
    assert [m["id"] for m in again["customer_matches"]] == [cust["id"]] and again["question"] is None, "the existing customer is suggested"
    assert task("/ai/propose-work-order", OPEN, "propose b", who=b)["result"]["data"]["customer_matches"] == [], "another owner's customers"
    assert task("/ai/propose-work-order", OPEN_NO_VISIT, "no visit")["result"]["data"]["diagnosis"] is None, "no visit when the text says so"

    # 2. the estimate: 100 + 200, cap 100; "when" is asked, and answered by saying it again with the first text
    e = task(f"/work-orders/{wo}/ai/estimate", ESTIMATE, "estimate")
    assert e["status"] == "completed" and e["result"]["data"]["question"] == "מתי מתקנים?" and e["result"]["data"]["when"] is None, "ask when"
    e = task(f"/work-orders/{wo}/ai/estimate", ESTIMATE + ". יום חמישי בתשע", "estimate with when")
    ed = e["result"]["data"]
    assert [(i["kind"], i["amount"]) for i in ed["items"]] == [("part", "100.00"), ("labor", "200.00")] and ed["overrun_cap"] == "100.00", "estimate"
    assert ed["when"]["mode"] == "datetime" and ed["when"]["local"].endswith("09:00") and ed["question"] is None, "when"
    pre = confirm(e, "confirm estimate")["prefill"]
    ag = ok(c.post(w("/agreements"), json=pre, headers=a), 201, "agreement from proposal")
    assert (ag["total_amount"], ag["is_estimate"], ag["overrun_cap"]) == ("354.00", True, "100.00"), "300 + VAT = 354"
    ok(c.post(w("/appointments"), json={"kind": "work", "starts_at": ed["when"]["starts_at"]}, headers=a), 201, "repair visit from proposal")
    ok(c.post(f"{API}/agreements/{ag['id']}/submit", json={"version": ag["version"]}, headers=a), 200, "submit")
    token = ok(c.post(w("/portal-link"), headers=a), 201, "link")["url"].split("#", 1)[1]
    pt = {"X-Portal-Token": token}

    def portal():
        return ok(c.get(f"{API}/portal", headers=pt), 200, "portal")

    it = next(i for i in portal()["agreements"] if i["id"] == ag["id"])
    ok(c.post(f"{API}/portal/decisions", json={"type": "agreement", "id": it["id"], "version": it["version"], "decision": "approved",
                                               "view_hash": it["view_hash"]}, headers=pt), 200, "customer approves")

    # 3. the pipe: 50 + VAT = 59, inside the overrun (100 -> 41 left); then the faucet: 150 + VAT = 177 needs the customer
    t1 = task(f"/work-orders/{wo}/ai/change", PIPE, "change 1")
    p1 = t1["result"]["data"]
    assert (p1["gross_total"], p1["overrun_remaining"], p1["suggestion"]) == ("59.00", "100.00", "within_overrun"), "pipe"
    ch = ok(c.post(w("/changes"), json=confirm(t1, "confirm change 1")["prefill"], headers=a), 201, "change from proposal")
    assert ch["additional_amount"] == "59.00", "59"
    applied = ok(c.post(f"{API}/changes/{ch['id']}/apply-permission", json={"permission_id": p1["permission_id"], "version": ch["version"],
                                                                         "scope_confirmed": True}, headers=a), 200, "apply (the professional's act)")
    assert applied["applied"] is True, "inside the overrun"
    t2 = task(f"/work-orders/{wo}/ai/change", FAUCET, "change 2")
    d2 = t2["result"]["data"]
    assert (d2["gross_total"], d2["overrun_remaining"], d2["suggestion"], d2["permission_id"]) == ("177.00", "41.00", "needs_approval", None), "faucet"
    ch2 = ok(c.post(w("/changes"), json=confirm(t2, "confirm change 2")["prefill"], headers=a), 201, "faucet change")
    assert ch2["additional_amount"] == "177.00" and ch2["status"] == "draft", "177, nothing applied"

    # 4. "אני מאחר ברבע שעה": 15 and 30 minutes after the confirmed time stay confirmed (the database's rule), 40 needs the customer
    base = datetime.now(timezone.utc).replace(second=0, microsecond=0) + timedelta(days=10)
    work = ok(c.post(w("/appointments"), json={"kind": "work", "starts_at": z(base)}, headers=a), 201, "work visit")
    it = next(i for i in portal()["appointments"] if i["id"] == work["id"])
    ok(c.post(f"{API}/portal/appointments/{work['id']}/response", json={"version": it["version"], "view_hash": it["view_hash"], "response": "confirm"},
              headers=pt), 200, "customer confirms the visit")

    def move(text, step):
        r = task(f"/appointments/{work['id']}/ai/reschedule", text, step)
        return r, r["result"]["data"]

    for text, minutes, expected, status in (("אני מאחר ברבע שעה", 15, "stays_confirmed", "confirmed"), ("אני מאחר ברבע שעה", 30, "stays_confirmed", "confirmed"),
                                           ("אני מאחר בעשר דקות", 40, "needs_customer_approval", "proposed")):
        r, rd = move(text, "reschedule " + str(minutes))
        assert (rd["expected"], rd["starts_at"]) == (expected, z(base + timedelta(minutes=minutes))), f"proposal for {minutes}"
        body = confirm(r, "confirm reschedule")["prefill"]
        assert body.pop("appointment_id") == work["id"] == rd["appointment_id"], "the proposal names its appointment (the route takes it from the URL)"
        moved = ok(c.post(f"{API}/appointments/{work['id']}/reschedule", json=body, headers=a), 200, "reschedule")
        assert moved["status"] == status, f"the database agrees at {minutes}"
    ok(c.post(f"{API}/appointments/{work['id']}/reschedule", json={"version": 1, "starts_at": z(base + timedelta(days=1))}, headers=a), 409, "old version")

    # 5. finishing: two lines, and only the professional's own steps complete the job
    f = task(f"/work-orders/{wo}/ai/completion", FINISH, "completion")
    assert f["result"]["data"]["lines"] == ["החלפתי סיפון וצינור", "בדקתי, אין נזילה"], "two lines"
    assert ok(c.get(f"{API}/work-orders/{wo}", headers=a), 200, "still open")["status"] != "completed", "a proposal does not complete the job"
    ok(c.post(w("/complete"), headers=a), 200, "complete")
    ok(c.post(w("/completion-summary"), json=confirm(f, "confirm completion")["prefill"], headers=a), 201, "summary from proposal")

    # 6. "מה המצב אצל דנה?": one match -> the card; two matches -> one question, and the choice must be one of them
    lk = task("/ai/lookup", "מה המצב אצל דנה?", "lookup")
    assert [x["id"] for x in lk["result"]["data"]["candidates"]] == [cust["id"]] and lk["result"]["data"]["question"] is None, "one match"
    ok(c.get(f"{API}/customers/{confirm(lk, 'confirm lookup')['prefill']['customer_id']}/summary", headers=a), 200, "the card")
    other = ok(c.post(f"{API}/customers", json={"full_name": "דנה לוי", "phone": "050-000-0002", "address": "הנשיא 3"}, headers=a), 201, "second dana")
    lk = task("/ai/lookup", "מה המצב אצל דנה?", "lookup 2")
    assert len(lk["result"]["data"]["candidates"]) == 2 and lk["result"]["data"]["question"] == "מי מהן?", "two matches"
    confirm(lk, "no choice", None, 422)
    confirm(lk, "a stranger", {"customer_id": "00000000-0000-4000-8000-000000000000"}, 422)
    pick = confirm(lk, "choice", {"customer_id": other["id"]})["prefill"]["customer_id"]
    ok(c.get(f"{API}/customers/{pick}/summary", headers=a), 200, "the chosen card")
    nb = task("/ai/lookup", "מה המצב אצל דנה?", "lookup b", who=b)
    assert nb["status"] == "needs_clarification" and nb["result"]["data"] is None, "another owner sees nothing"

    # 7. isolation
    task(f"/work-orders/{wo}/ai/estimate", ESTIMATE, "estimate b", who=b, status=404)
    task(f"/work-orders/{wo}/ai/change", PIPE, "change b", who=b, status=404)
    task(f"/work-orders/{wo}/ai/completion", FINISH, "completion b", who=b, status=404)
    task(f"/appointments/{work['id']}/ai/reschedule", "אני מאחר ברבע שעה", "reschedule b", who=b, status=404)
