"""The round 3 (reminders) story through the API, plus one simulated send. Shared by the offline test (fake Supabase) and the
opt-in live test, so the live run repeats what was verified offline. `ok(response, status, step)` fails with the step name, never a body.
`send()` runs the sender once (simulated) and returns its counters. On DEV it may also send other pending rows: harmless, the sender
only simulates and marks every row it touches as simulated."""
from datetime import datetime, timedelta, timezone

from tests.appointment_flow import z

API = "/api/v1"
TIME = ("day_before", "hours_before")


def reminder_story(c, a, b, w, ok, send):
    """a, b: auth headers of two different professionals; w: an open work order of a."""
    start = datetime.now(timezone.utc).replace(second=0, microsecond=0) + timedelta(days=12)

    def items(ap, step, hdr=a):
        return ok(c.get(f"{API}/appointments/{ap}/reminders?limit=100", headers=hdr), 200, step)

    def live(body, kinds=None):
        return [i for i in body["items"] if i["status"] != "cancelled" and (kinds is None or i["kind"] in kinds)]

    ap = ok(c.post(f"{API}/work-orders/{w}/appointments", json={"kind": "work", "starts_at": z(start)}, headers=a), 201, "create")
    body = items(ap["id"], "list after create")
    assert body["prefs"] == {"day_before": True, "hours_before": 3} and body["items"] == [], "defaults and nothing queued for a proposal"
    assert body["copy_text"] is None, "no copy text while the customer has not confirmed"

    # the customer confirms through the portal link: the time reminders appear, and the professional is told
    token = ok(c.post(f"{API}/work-orders/{w}/portal-link", headers=a), 201, "link")["url"].split("#", 1)[1]
    pt = {"X-Portal-Token": token}
    it = next(i for i in ok(c.get(f"{API}/portal", headers=pt), 200, "portal")["appointments"] if i["id"] == ap["id"])
    ok(c.post(f"{API}/portal/appointments/{ap['id']}/response", json={"version": it["version"], "view_hash": it["view_hash"], "response": "confirm"},
              headers=pt), 200, "confirm")
    body = items(ap["id"], "list after confirm")
    assert body["copy_text"].startswith("מה סיכמנו: ") and "בשעה" in body["copy_text"] and "http" not in body["copy_text"], "copy text"
    assert len(live(body, TIME)) == 8, "two sides x two channels x two kinds"
    assert sorted((i["audience"], i["channel"]) for i in live(body, ("response",))) == [("professional", "email"), ("professional", "sms")], "response notices"
    assert all(i["status"] == "pending" and not i["simulated"] for i in body["items"]), "nothing sent yet"
    assert set(body["items"][0]) == {"audience", "channel", "kind", "send_at", "status", "simulated", "error_code"}, "item shape"
    ok(c.get(f"{API}/appointments/{ap['id']}/reminders", headers=b), 404, "isolation get")
    ok(c.put(f"{API}/appointments/{ap['id']}/reminders", json={"day_before": False, "hours_before": 5}, headers=b), 404, "isolation put")

    # prefs: validation, then day_before off and 5 hours
    for bad in ({"day_before": False, "hours_before": 0}, {"day_before": False, "hours_before": 24}, {"day_before": "false", "hours_before": 5},
                {"day_before": False, "hours_before": "5"}, {"day_before": False, "hours_before": True}, {"day_before": False},
                {"hours_before": 5}, {"day_before": False, "hours_before": 5, "owner_id": "x"}):
        ok(c.put(f"{API}/appointments/{ap['id']}/reminders", json=bad, headers=a), 422, f"bad prefs {sorted(bad)}")
    assert ok(c.put(f"{API}/appointments/{ap['id']}/reminders", json={"day_before": False, "hours_before": 5}, headers=a), 200, "prefs") \
        == {"day_before": False, "hours_before": 5}
    body = items(ap["id"], "list after prefs")
    assert [i["kind"] for i in live(body, TIME)] == ["hours_before"] * 4, "only the hours reminder is left"
    assert ok(c.put(f"{API}/appointments/{ap['id']}/reminders", json={"day_before": True, "hours_before": None}, headers=a), 200, "prefs again") \
        == {"day_before": True, "hours_before": None}
    assert {i["kind"] for i in live(items(ap["id"], "list day only"), TIME)} == {"day_before"}, "only the day before"

    # the professional moves it: old pending rows are cancelled, the customer is told at once, a simulated send marks the rows
    ok(c.post(f"{API}/appointments/{ap['id']}/reschedule", json={"version": 2, "starts_at": z(start + timedelta(days=1))}, headers=a), 200, "reschedule")
    body = items(ap["id"], "list after reschedule")
    assert live(body, TIME) == [] and sorted((i["channel"], i["kind"]) for i in live(body)) == [("email", "changed"), ("sms", "changed")], "changed notices"
    assert "response" not in {i["kind"] for i in live(body)}, "the old response was cancelled"
    counters = send()
    assert counters["finish_errors"] == 0, "every result recorded"
    body = items(ap["id"], "list after send")
    by = {i["channel"]: i for i in live(body)}
    assert (by["sms"]["status"], by["sms"]["simulated"], by["sms"]["error_code"]) == ("sent", True, None), "sms simulated"
    assert (by["email"]["status"], by["email"]["error_code"]) == ("skipped", "no_destination"), "no e-mail address: skipped, sms unaffected"
    send()  # a second run finds nothing of ours to send
    assert [i["status"] for i in live(items(ap["id"], "list after second send"))].count("sent") == 1, "never sent twice"

    # cancel: a cancellation notice, no time reminders, no more settings
    cur = ok(c.get(f"{API}/work-orders/{w}/appointments", headers=a), 200, "appointments")["items"]
    me = next(x for x in cur if x["id"] == ap["id"])
    ok(c.post(f"{API}/appointments/{ap['id']}/cancel", json={"version": me["version"]}, headers=a), 200, "cancel")
    body = items(ap["id"], "list after cancel")
    assert live(body, TIME) == [] and sorted(i["kind"] for i in live(body, ("cancelled",))) == ["cancelled", "cancelled"], "cancel notices"
    assert body["copy_text"] is None, "nothing to copy for a cancelled appointment"
    ok(c.put(f"{API}/appointments/{ap['id']}/reminders", json={"day_before": True, "hours_before": 3}, headers=a), 409, "prefs on a cancelled appointment")
