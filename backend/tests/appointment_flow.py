"""The round 2 (appointments) story through the API only. Shared by the offline test (fake Supabase) and the opt-in live test, so the
live run repeats exactly what was verified offline. `ok(response, status, step)` fails with the step name, never a body."""
from datetime import datetime, timedelta, timezone

API = "/api/v1"


def z(d: datetime) -> str:
    return d.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")  # no plus sign: safe in a query string


def appointment_story(c, a, b, w, ok):
    """a, b: auth headers of two different professionals; w: an open work order of a. Needs VAT 18.00."""
    base = datetime.now(timezone.utc).replace(second=0, microsecond=0) + timedelta(days=10)

    def at(minutes):
        return z(base + timedelta(minutes=minutes))

    def wo(path):
        return f"{API}/work-orders/{w}{path}"

    assert ok(c.get(f"{API}/settings/vat", headers=a), 200, "vat rate")["vat_rate"] == "18.00", "the story needs the VAT rate 18.00"

    # an agreed price first: nothing about the visit may ever move it
    ag = ok(c.post(wo("/agreements"), json={"total_amount": "1000.00", "terms": "הסכם"}, headers=a), 201, "agreement")
    ok(c.post(f"{API}/agreements/{ag['id']}/submit", json={"version": ag["version"]}, headers=a), 200, "submit agreement")
    token = ok(c.post(wo("/portal-link"), headers=a), 201, "link")["url"].split("#", 1)[1]
    pt = {"X-Portal-Token": token}

    def portal():
        return ok(c.get(f"{API}/portal", headers=pt), 200, "portal view")

    item = next(i for i in portal()["agreements"] if i["id"] == ag["id"])
    ok(c.post(f"{API}/portal/decisions", json={"type": "agreement", "id": item["id"], "version": item["version"], "decision": "approved",
                                               "view_hash": item["view_hash"]}, headers=pt), 200, "approve agreement")

    def agreed(step):
        assert ok(c.get(wo("/summary"), headers=a), 200, step)["agreed_total"] == "1000.00", step + ": the agreed total moved"
        assert portal()["agreed_total"] == "1000.00", step + ": the portal agreed total moved"

    def mine(id):
        return next(i for i in portal()["appointments"] if i["id"] == id)

    def respond(item, response, expect=200, step="response", **over):
        body = {"version": item["version"], "view_hash": item.get("view_hash", "0" * 64), "response": response, **over}
        return ok(c.post(f"{API}/portal/appointments/{item['id']}/response", json=body, headers=pt), expect, step)

    def resched(ap, minutes, expect=200, step="reschedule", version=None):
        return ok(c.post(f"{API}/appointments/{ap['id']}/reschedule", json={"version": version or ap["version"], "starts_at": at(minutes)}, headers=a),
                  expect, step)

    # 1. a paid diagnosis visit: 100 + 18% = 118, proposed, waiting for the customer
    visit = ok(c.post(wo("/appointments"), json={"kind": "diagnosis", "starts_at": at(0), "net_amount": "100", "add_vat": True, "note": "ביקור ראשון"},
                      headers=a), 201, "create visit")
    assert (visit["status"], visit["version"], visit["fee_total"], visit["vat_rate"], visit["needs_customer_approval"]) == ("proposed", 1, "118.00", "18.00", True), "visit"
    ok(c.post(wo("/appointments"), json={"kind": "work", "starts_at": at(60), "net_amount": "50"}, headers=a), 422, "a work slot has no fee")
    ok(c.post(wo("/appointments"), json={"kind": "work", "starts_at": z(base - timedelta(days=30))}, headers=a), 422, "past start")
    ok(c.get(wo("/appointments"), headers=b), 404, "isolation list")
    item = mine(visit["id"])
    assert item["actions"] == ["confirm", "decline", "other_time"] and item["fee"] == {"net_amount": "100.00", "vat_rate": "18.00", "total": "118.00"}, "portal item"
    assert portal()["professional"].keys() == {"business_name", "full_name", "phone", "website", "a11y_contact_name", "a11y_contact_phone", "a11y_contact_email"}, "professional contact"
    agreed("after proposal")

    # 2. the customer: a tampered page, a stale version, then the real confirm; a replay changes nothing
    respond({**item, "view_hash": "0" * 64}, "confirm", 409, "tampered hash")
    respond({**item, "version": 9}, "confirm", 409, "stale version")
    done = respond(item, "confirm", 200, "confirm")
    assert (done["status"], done["version"]) == ("confirmed", 2), "confirmed v2"
    respond(item, "confirm", 409, "replay")

    # 3. a delay of 15 minutes stays confirmed; the stale page of the professional is refused
    delayed = resched(visit, 15, version=2, step="delay 15")
    assert (delayed["status"], delayed["version"], delayed["needs_customer_approval"]) == ("confirmed", 3, False), "delay stays confirmed"
    resched(visit, 20, 409, "stale reschedule", version=2)
    # 4. 20 minutes more is 35 from the confirmed time: back to the customer
    back = resched(visit, 35, version=3, step="delay 35")
    assert (back["status"], back["version"], back["needs_customer_approval"]) == ("proposed", 4, True), "35 minutes needs approval"
    respond(item, "decline", 409, "old page after the change")

    # 5. the customer asks for another time; the professional moves it there; the customer confirms
    asked = respond(mine(visit["id"]), "other_time", 200, "other time", requested_starts_at=at(120), note="אחר הצהריים מתאים יותר")
    assert asked["status"] == "change_requested", "change requested"
    mine_now = ok(c.get(wo("/appointments"), headers=a), 200, "list")["items"][0]
    assert mine_now["status"] == "change_requested" and mine_now["response_note"] == "אחר הצהריים מתאים יותר" and mine_now["requested_starts_at"], "professional sees the request"
    moved = resched(visit, 120, version=asked["version"], step="reschedule to the requested time")
    assert (moved["status"], moved["needs_customer_approval"]) == ("proposed", True), "proposed again"
    respond(mine(visit["id"]), "confirm", 200, "confirm again")

    # 6. the calendar files: same event, rising sequence, nothing about money
    got = [c.get(f"{API}/appointments/{visit['id']}/calendar.ics", headers=a), c.get(f"{API}/portal/appointments/{visit['id']}/calendar.ics", headers=pt)]
    assert [r.status_code for r in got] == [200, 200] and all(r.headers["content-type"].startswith("text/calendar") for r in got), "ics responses"
    pro_ics, cust_ics = got[0].text, got[1].text
    for text in (pro_ics, cust_ics):
        assert f"UID:appt-{visit['id']}@ma-sikamnoo" in text and "SEQUENCE:6" in text and "STATUS:CONFIRMED" in text, "ics identity"
        assert "118.00" not in text and token not in text and "http" not in text, "ics leaks"
    assert "050" in pro_ics.replace("\r\n ", "") or "הרצל" in pro_ics.replace("\r\n ", ""), "professional's file names the customer"
    ok(c.get(f"{API}/appointments/{visit['id']}/calendar.ics", headers=b), 404, "ics isolation")
    agreed("after the visit")

    # 7. a work appointment, then cancelled; the customer's page can no longer act
    work = ok(c.post(wo("/appointments"), json={"kind": "work", "starts_at": at(60 * 24 * 2), "duration_minutes": 240}, headers=a), 201, "work slot")
    assert work["fee_total"] is None and work["kind"] == "work", "no fee on work"
    respond(mine(work["id"]), "confirm", 200, "confirm work")
    ok(c.post(f"{API}/appointments/{work['id']}/cancel", json={"version": 1}, headers=a), 409, "cancel with a stale version")
    cancelled = ok(c.post(f"{API}/appointments/{work['id']}/cancel", json={"version": 2}, headers=a), 200, "cancel")
    assert cancelled["status"] == "cancelled" and cancelled["version"] == 3, "cancelled v3"
    ok(c.post(f"{API}/appointments/{work['id']}/cancel", json={"version": 3}, headers=a), 409, "cancel twice")
    ok(c.post(f"{API}/appointments/{work['id']}/reschedule", json={"version": 3, "starts_at": at(60 * 30)}, headers=a), 409, "reschedule a cancelled one")
    gone = mine(work["id"])
    assert gone["status"] == "cancelled" and gone["actions"] == [] and not gone["awaiting_response"], "customer cannot act on a cancelled one"
    respond(gone, "confirm", 409, "respond to a cancelled one")
    assert "STATUS:CANCELLED" in c.get(f"{API}/portal/appointments/{work['id']}/calendar.ics", headers=pt).text, "cancelled ics"

    # 8. my appointments: a window, the cancelled one only on request, nobody else's
    window = {"from": z(base - timedelta(days=1)), "to": z(base + timedelta(days=10))}
    listed = ok(c.get(f"{API}/appointments", params=window, headers=a), 200, "my appointments")["items"]
    ids = [i["id"] for i in listed]
    assert visit["id"] in ids and work["id"] not in ids and listed[0]["customer_name"] and listed[0]["work_order_title"], "my list"
    assert work["id"] in [i["id"] for i in ok(c.get(f"{API}/appointments", params={**window, "include_cancelled": "true"}, headers=a), 200, "with cancelled")["items"]], "cancelled on request"
    assert ok(c.get(f"{API}/appointments", params=window, headers=b), 200, "my list B")["items"] == [], "isolation"
    ok(c.get(f"{API}/appointments", params={**window, "to": z(base + timedelta(days=200))}, headers=a), 422, "range over 92 days")

    # 9. the timeline: the database wrote it, a professional cannot
    ok(c.post(wo("/events"), json={"event_type": "appointment", "description": "x", "source_type": "original"}, headers=a), 422, "no forged event")
    events = ok(c.get(wo("/events"), headers=a), 200, "timeline")["items"]
    assert sum(e["event_type"] == "appointment" for e in events) >= 9, "appointment events"
    agreed("end")
