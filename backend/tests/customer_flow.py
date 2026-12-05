"""The round 4b story (search, card, itemised bill) through the API only. Shared by the offline test (fake Supabase) and the opt-in
live test. `ok(response, status, step)` fails with the step name, never a body. `tag` makes the customer's name unique."""
API = "/api/v1"
ITEMS = [{"kind": "part", "description": "ברז", "amount": "100.00"}, {"kind": "labor", "description": "עבודה", "amount": "200"}]


def customer_story(c, a, b, ok, tag):
    """a, b: auth headers of two different professionals. Needs VAT 18.00."""
    cust = ok(c.post(f"{API}/customers", json={"full_name": f"דנה {tag}", "phone": "050-123-4567", "address": f"הרצל 1 {tag}"}, headers=a), 201, "customer")

    def find(q, who=a, expect=200):
        r = ok(c.get(f"{API}/customers", params={"q": q}, headers=who), expect, "search " + q[:10])
        return r["items"] if expect == 200 else r

    assert [x["id"] for x in find(tag)] == [cust["id"]] and find(tag)[0]["active_work_order"] is None, "search by name"
    assert cust["id"] in [x["id"] for x in find("050-123-45")], "search by phone"
    assert find(f"{tag}%") == [] and find("%%") == [], "wildcards are literal"
    assert find(f"{tag}", b) == [], "search isolation"
    find("a", expect=422)
    find("x" * 61, expect=422)

    card = ok(c.get(f"{API}/customers/{cust['id']}/summary", headers=a), 200, "empty card")
    assert card["current_work"] is None and card["previous_count"] == 0, "empty card"
    ok(c.get(f"{API}/customers/{cust['id']}/summary", headers=b), 404, "card isolation")

    w = ok(c.post(f"{API}/work-orders", json={"customer_id": cust["id"], "title": f"עבודה {tag}"}, headers=a), 201, "work order")["id"]
    ok(c.patch(f"{API}/work-orders/{w}", json={"status": "open"}, headers=a), 200, "open")
    assert find(tag)[0]["active_work_order"] == {"id": w, "title": f"עבודה {tag}", "status": "open", "next_visit_at": None}, "active work order"

    ag = ok(c.post(f"{API}/work-orders/{w}/agreements", json={"items": ITEMS, "add_vat": True, "is_estimate": True, "terms": "הערכה"}, headers=a), 201, "agreement")
    ok(c.post(f"{API}/agreements/{ag['id']}/submit", json={"version": ag["version"]}, headers=a), 200, "submit")
    assert ok(c.get(f"{API}/customers/{cust['id']}/summary", headers=a), 200, "card pending")["current_work"]["pending"] == ["awaiting_customer"], "pending code"
    token = ok(c.post(f"{API}/work-orders/{w}/portal-link", headers=a), 201, "link")["url"].split("#", 1)[1]
    pt = {"X-Portal-Token": token}
    item = ok(c.get(f"{API}/portal", headers=pt), 200, "portal")["agreements"][0]
    ok(c.post(f"{API}/portal/decisions", json={"type": "agreement", "id": item["id"], "version": item["version"], "decision": "approved",
                                               "view_hash": item["view_hash"]}, headers=pt), 200, "approve")

    work = ok(c.get(f"{API}/customers/{cust['id']}/summary", headers=a), 200, "card")["current_work"]
    assert work["id"] == w and work["pending"] == [] and work["agreed_total"] == "354.00", "card after approval"
    bill = ok(c.get(f"{API}/work-orders/{w}/bill", headers=a), 200, "bill")
    assert bill["total"] == "354.00" == bill["estimate_total"] and bill["vat"] == {"rate": "18.00", "amount": "54.00"}, "bill figures"
    assert [x["amount"] for x in bill["lines"]] == ["100.00", "200.00"] and bill["changes"] == [] and bill["visit_fee"] is None, "bill lines"
    assert ok(c.get(f"{API}/portal", headers=pt), 200, "portal bill")["bill"] == bill, "portal bill equals the professional's"
    ok(c.get(f"{API}/work-orders/{w}/bill", headers=b), 404, "bill isolation")


def history_story(c, a, b, ok, tag):
    """Round 4c: a spoken request becomes a proposal, confirm gives the prefill, and the matching GET answers (what the frontend does).
    a, b: two professionals. Needs VAT 18.00. The customer is found by a phone made from `tag`, so repeated live runs never meet."""
    phone = "052-" + f"{int(tag, 16) % 10_000_000:07d}"
    cust = ok(c.post(f"{API}/customers", json={"full_name": f"דנה {tag}", "phone": phone, "address": f"הרצל 1 {tag}"}, headers=a), 201, "customer")
    ids = []
    for n in range(2):
        w = ok(c.post(f"{API}/work-orders", json={"customer_id": cust["id"], "title": f"עבודה {n} {tag}"}, headers=a), 201, "work order")["id"]
        ok(c.patch(f"{API}/work-orders/{w}", json={"status": "open"}, headers=a), 200, "open")
        ids.append(w)
    ag = ok(c.post(f"{API}/work-orders/{ids[0]}/agreements", json={"items": ITEMS, "add_vat": True, "is_estimate": True, "terms": "הערכה"}, headers=a), 201, "agreement")
    ok(c.post(f"{API}/agreements/{ag['id']}/submit", json={"version": ag["version"]}, headers=a), 200, "submit")
    pt = {"X-Portal-Token": ok(c.post(f"{API}/work-orders/{ids[0]}/portal-link", headers=a), 201, "link")["url"].split("#", 1)[1]}
    item = ok(c.get(f"{API}/portal", headers=pt), 200, "portal")["agreements"][0]
    ok(c.post(f"{API}/portal/decisions", json={"type": "agreement", "id": item["id"], "version": item["version"], "decision": "approved",
                                               "view_hash": item["view_hash"]}, headers=pt), 200, "approve")

    def ask(text, who=a):
        t = ok(c.post(f"{API}/ai/lookup", json={"text": text}, headers=who), 201, "lookup")
        if t["status"] != "completed":
            return t, None
        assert [x["id"] for x in t["result"]["data"]["candidates"]] == [cust["id"]], "the stored customer, found by phone"
        return t, ok(c.post(f"{API}/ai/tasks/{t['id']}/confirm", headers=who), 200, "confirm")["prefill"]

    def get(pre, **extra):
        params = {k: pre[k] for k in ("from", "to") if k in pre}
        return ok(c.get(f"{API}/customers/{pre['customer_id']}/history", params={**params, **extra}, headers=a), 200, "history")

    t, pre = ask(f"כמה גביתי מלקוח {phone} השנה")
    assert t["result"]["data"]["intent"] == "period_sum" and pre["view"] == "history" and {"from", "to"} <= set(pre), "sum prefill"
    h = get(pre)
    assert h["totals"] == {"jobs": 2, "agreed_total_sum": "354.00", "visit_fees_sum": "0.00"}, "sum totals equal the engine"
    assert sorted(i["agreed_total"] for i in h["items"]) == ["0.00", "354.00"], "per job totals"
    t, pre = ask(f"תראה לי את ההיסטוריה של {phone}")
    assert pre["view"] == "history" and "from" not in pre and get(pre)["totals"]["jobs"] == 2, "history, no period"
    t, pre = ask(f"מה עשיתי בפעם הקודמת אצל {phone}")
    assert pre["view"] == "last_job" and get(pre, limit=1)["items"][0]["work_order_id"] == ids[1], "the last job is the newest one"
    assert ask(f"כמה גביתי מלקוח {phone}")[0]["status"] == "needs_clarification", "a sum without a period is a question"
    ok(c.get(f"{API}/customers/{cust['id']}/history", headers=b), 404, "history isolation")
    assert ask(f"כמה גביתי מלקוח {phone} השנה", b)[0]["status"] == "needs_clarification", "another owner finds nobody"
