"""The round 1 (money) story through the API only. Shared by the offline test (fake Supabase) and the opt-in live test, so the
live run repeats exactly what was verified offline. `ok(response, status, step)` fails with the step name, never a body."""
API = "/api/v1"
ITEMS = [{"kind": "part", "description": "ברז", "amount": "100.00"}, {"kind": "labor", "description": "עבודה", "amount": "200"}]


def money_story(c, a, b, w, ok):
    """a, b: auth headers of two different professionals; w: an open work order of a. Needs VAT 18.00 and no overrun yet."""
    def wo(path):
        return f"{API}/work-orders/{w}{path}"

    rate = ok(c.get(f"{API}/settings/vat", headers=a), 200, "vat rate")["vat_rate"]
    assert rate == "18.00", f"the story needs the VAT rate 18.00, this project has {rate}"

    # an estimate with a part whose price is not known yet stays a draft and never reaches the customer
    draft = ok(c.post(wo("/agreements"), json={"items": [ITEMS[0], {"kind": "part", "description": "חלק", "amount": None}],
                                               "is_estimate": True, "terms": "טיוטה"}, headers=a), 201, "unknown draft")
    assert draft["has_unknown"] is True and draft["status"] == "draft" and draft["subtotal"] == "100.00", "unknown draft shape"

    ag = ok(c.post(wo("/agreements"), json={"items": ITEMS, "add_vat": True, "is_estimate": True, "overrun_cap": "100", "terms": "הערכה"},
                   headers=a), 201, "agreement")
    assert (ag["subtotal"], ag["vat_amount"], ag["total_amount"], ag["vat_rate"], ag["overrun_cap"]) == ("300.00", "54.00", "354.00", "18.00", "100.00"), "agreement figures"
    ok(c.post(f"{API}/agreements/{ag['id']}/submit", json={"version": ag["version"]}, headers=a), 200, "submit agreement")

    token = ok(c.post(wo("/portal-link"), headers=a), 201, "link")["url"].split("#", 1)[1]
    pt = {"X-Portal-Token": token}

    def portal():
        return ok(c.get(f"{API}/portal", headers=pt), 200, "portal view")

    def decide(kind, item, tamper=False, expect=200, step="decision"):
        body = {"type": kind, "id": item["id"], "version": item["version"], "decision": "approved",
                "view_hash": "0" * 64 if tamper else item["view_hash"]}
        return ok(c.post(f"{API}/portal/decisions", json=body, headers=pt), expect, step)

    item = next(i for i in portal()["agreements"] if i["id"] == ag["id"])
    assert item["items"][1]["amount"] == "200.00" and item["overrun_cap"] == "100.00" and item["total_amount"] == "354.00", "portal agreement"
    decide("agreement", item, step="approve agreement")
    perms = ok(c.get(wo("/permissions"), headers=a), 200, "permissions")["items"]
    perm = next(p for p in perms if p["agreement_id"] == ag["id"])
    assert (perm["maximum_amount"], perm["status"]) == ("100.00", "approved"), "overrun permission"
    summary = ok(c.get(wo("/summary"), headers=a), 200, "summary")
    assert summary["agreed_total"] == "354.00" and summary["permissions"][0]["maximum"] == "100.00", "summary after agreement"

    # a change that moves between net and items and back keeps its figures (JSON null handling of the database API)
    ch = ok(c.post(wo("/changes"), json={"description": "צינור", "net_amount": "50", "add_vat": True}, headers=a), 201, "change")
    for patch, step in (({"items": [{"kind": "part", "description": "צינור", "amount": "50"}]}, "net to items"), ({"net_amount": "50"}, "items to net"),
                        ({"items": [{"kind": "part", "description": "צינור", "amount": "50"}]}, "net to items again")):
        ch = ok(c.patch(f"{API}/changes/{ch['id']}", json=patch, headers=a), 200, step)
        assert ch["additional_amount"] == "59.00" and ch["vat_amount"] == "9.00", step + " figures"
    assert ch["items"] is not None and ch["net_amount"] is None, "final mode is items"
    applied = ok(c.post(f"{API}/changes/{ch['id']}/apply-permission", json={"permission_id": perm["id"], "version": ch["version"], "scope_confirmed": True},
                        headers=a), 200, "apply 59")
    assert applied == {"applied": True}, "apply 59"
    summary = ok(c.get(wo("/summary"), headers=a), 200, "summary 413")
    assert summary["agreed_total"] == "413.00" and summary["permissions"][0]["remaining"] == "41.00", "413 and 41"

    over = ok(c.post(wo("/changes"), json={"description": "מעבר", "items": [{"kind": "labor", "description": "עבודה", "amount": "150"}], "add_vat": True},
                     headers=a), 201, "change 177")
    assert over["additional_amount"] == "177.00", "177"
    applied = ok(c.post(f"{API}/changes/{over['id']}/apply-permission", json={"permission_id": perm["id"], "version": over["version"], "scope_confirmed": True},
                        headers=a), 200, "apply 177")
    assert applied == {"applied": False}, "177 refused by the cap"
    over = ok(c.post(f"{API}/changes/{over['id']}/submit", json={"version": over["version"]}, headers=a), 200, "submit 177")
    item = next(i for i in portal()["changes"] if i["id"] == over["id"])
    decide("change_request", item, tamper=True, expect=409, step="stale hash")
    decide("change_request", item, step="approve 177")
    assert ok(c.get(wo("/summary"), headers=a), 200, "summary 590")["agreed_total"] == "590.00", "590"

    # the customer's update: seen twice is fine, one question only
    v = portal()
    assert v["overrun"] == {"maximum": "100.00", "used": "59.00", "remaining": "41.00"} and len(v["updates"]) == 1, "portal overrun and update"
    uid = v["updates"][0]["id"]
    for step in ("seen", "seen again"):
        ok(c.post(f"{API}/portal/updates/{uid}/seen", headers=pt), 200, step)
    ok(c.post(f"{API}/portal/updates/{uid}/question", json={"question": "כמה זמן זה לוקח?"}, headers=pt), 200, "question")
    ok(c.post(f"{API}/portal/updates/{uid}/question", json={"question": "שוב"}, headers=pt), 409, "second question")
    mine = ok(c.get(wo("/updates"), headers=a), 200, "updates list")["items"]
    assert len(mine) == 1 and mine[0]["seen_at"] and mine[0]["question"] == "כמה זמן זה לוקח?", "updates list content"
    ok(c.get(wo("/updates"), headers=b), 404, "isolation updates")
    assert ok(c.get(f"{API}/portal", headers=pt), 200, "portal end")["agreed_total"] == "590.00", "portal 590"
