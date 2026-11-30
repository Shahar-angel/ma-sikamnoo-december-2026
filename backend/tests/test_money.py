"""P4b round 1: itemised money, VAT, agreed overrun, customer updates (API level; the database rules are in supabase/tests)."""
import copy

import pytest

from tests.conftest import A, B, hdr
from tests.helpers import API, decide, link, open_wo, post, ptok, submit, view
from tests.test_auth import err

ITEMS = [{"kind": "part", "description": "ברז", "amount": "100.00"}, {"kind": "labor", "description": "עבודה", "amount": "200"}]


def line(amount="1.00", kind="part", description="x"):
    return {"kind": kind, "description": description, "amount": amount}


def agr(client, w, who=A, **body):
    return post(client, f"/work-orders/{w['id']}/agreements", {"terms": "תנאים", **body}, who)


def chg(client, w, who=A, **body):
    return post(client, f"/work-orders/{w['id']}/changes", {"description": "תוספת", **body}, who)


def ok(r, status=201):
    assert r.status_code == status, r.text
    return r.json()


def approve(client, tok, kind, row):
    item = next(i for i in view(client, tok)[{"agreement": "agreements", "change_request": "changes"}[kind]] if i["id"] == row["id"])
    r = decide(client, tok, kind, item)
    assert r.status_code == 200, r.text


def apply(client, change, perm):
    return post(client, f"/changes/{change['id']}/apply-permission", {"permission_id": perm["id"], "version": change["version"], "scope_confirmed": True})


def perms(client, w):
    return client.get(f"{API}/work-orders/{w['id']}/permissions", headers=hdr()).json()["items"]


def summary(client, w):
    return client.get(f"{API}/work-orders/{w['id']}/summary", headers=hdr()).json()


def story(client):
    """Estimate 100 + 200 with VAT and an overrun of 100, approved; one change of 50 + VAT applied inside the cap."""
    w = open_wo(client)
    a = ok(agr(client, w, items=ITEMS, add_vat=True, overrun_cap="100", is_estimate=True))
    submit(client, "agreements", a)
    tok = link(client, w)
    approve(client, tok, "agreement", a)
    p = perms(client, w)[0]
    c1 = ok(chg(client, w, items=[line("50", description="צינור")], add_vat=True))
    assert ok(apply(client, c1, p), 200) == {"applied": True}
    return w, a, p, c1, tok


# ---- input schemas ----
AGR_OK = [{"total_amount": "10.00"}, {"items": [line(5)]}, {"net_amount": "10"}, {"items": [line()]}, {"items": [line()], "add_vat": True}, {"net_amount": "0", "add_vat": True},
          {"items": [line(None)], "is_estimate": True}, {"items": [line("5")], "overrun_cap": "0.01"}, {"net_amount": "1", "is_estimate": True},
          {"items": [line(description="<b>שלום</b> & \"x\"")]}, {"items": [line("1")] * 50}]
AGR_BAD = [{}, {"total_amount": "1", "net_amount": "1"}, {"total_amount": "1", "items": [line()]}, {"net_amount": "1", "items": [line()]},
           {"total_amount": "1", "add_vat": True}, {"net_amount": "1", "add_vat": "true"}, {"net_amount": "1", "add_vat": 1}, {"net_amount": "1", "add_vat": None},
           {"items": []}, {"items": [line()] * 51}, {"items": [line(None)]}, {"items": [line(None)], "is_estimate": "yes"},
           {"items": [{"kind": "part", "description": "x"}]}, {"items": [{**line(), "extra": 1}]}, {"items": [line(1.234)]},
           {"items": [line("-1")]}, {"items": [line("1.234")]}, {"items": [line("NaN")]}, {"items": [line("1e3")]},
           {"items": [line(description="   ")]}, {"items": [line(description="x" * 201)]}, {"items": [line(description="a\x00b")]},
           {"items": [line(description="a\nb")]}, {"items": [line(kind="gift")]}, {"items": ["x"]}, {"items": "x"}, {"items": {"a": 1}},
           {"net_amount": "-1"}, {"net_amount": "10000000000"}, {"net_amount": "1e3"}, {"net_amount": "NaN"}, {"net_amount": 1.234},
           {"items": [line("9999999999.99"), line("0.01")]}, {"net_amount": "1", "overrun_cap": "0"}, {"net_amount": "1", "overrun_cap": "-5"},
           {"net_amount": "1", "overrun_cap": 5.555}, {"net_amount": "1", "overrun_cap": "5", "currency": "USD"},
           {"net_amount": "1", "vat_rate": "0"}, {"net_amount": "1", "subtotal": "1"}, {"net_amount": "1", "has_unknown": True},
           {"net_amount": "1", "vat_amount": "0"}]


@pytest.mark.parametrize("body", AGR_OK)
def test_agreement_accepted(client, fake, body):
    w = open_wo(client)
    r = agr(client, w, **body)
    assert r.status_code == 201, r.text
    row = fake.tables["work_agreements"][-1]
    assert row["status"] == "draft" and row["subtotal"] is not None


@pytest.mark.parametrize("body", AGR_BAD)
def test_agreement_refused_before_the_database(client, fake, body):
    w = open_wo(client)
    err(agr(client, w, **body), 422, "validation_error")
    assert not fake.tables["work_agreements"]


CH_OK = [{}, {"additional_amount": "5"}, {"net_amount": "5"}, {"items": [line()]}, {"items": [line()], "add_vat": True}, {"net_amount": "5", "add_vat": True}]
CH_BAD = [{"additional_amount": "1", "net_amount": "1"}, {"additional_amount": "1", "items": [line()]}, {"net_amount": "1", "items": [line()]},
          {"add_vat": True}, {"additional_amount": "1", "add_vat": True}, {"items": [line(None)]}, {"items": []}, {"items": [line()] * 51},
          {"net_amount": "-1"}, {"items": [line("1.234")]}, {"items": [line(description="a\x07")]}, {"net_amount": "1", "vat_rate": "0"},
          {"net_amount": "1", "is_estimate": True}, {"net_amount": "1", "overrun_cap": "5"}, {"items": [line("9999999999.99"), line("1")]}]


@pytest.mark.parametrize("body", CH_OK)
def test_change_accepted_default_zero_only_when_nothing_given(client, fake, body):
    w = open_wo(client)
    out = ok(chg(client, w, **body))
    assert (out["additional_amount"] == "0.00") == (not body)


@pytest.mark.parametrize("body", CH_BAD)
def test_change_refused(client, fake, body):
    w = open_wo(client)
    err(chg(client, w, **body), 422, "validation_error")
    assert not fake.tables["change_requests"]


def test_database_overflow_is_422_not_502(client, fake):
    w = open_wo(client)
    fake.fail, fake.fail_table = (400, "22003"), "work_agreements"
    err(agr(client, w, net_amount="9999999999.99", add_vat=True), 422, "validation_error")
    # and for real in the fake: a total past numeric(12,2) after VAT
    fake.fail = None
    err(agr(client, w, net_amount="9999999999.99", add_vat=True), 422, "validation_error")
    err(chg(client, w, net_amount="9999999999.99", add_vat=True), 422, "validation_error")


# ---- outputs ----
def test_outputs_carry_lines_and_derived_money(client, fake):
    w = open_wo(client)
    a = ok(agr(client, w, items=[*ITEMS, line(None, description="חלק עתידי")], add_vat=True, overrun_cap="100", is_estimate=True))
    assert a["items"][1] == {"kind": "labor", "description": "עבודה", "amount": "200.00"} and a["items"][2]["amount"] is None
    assert (a["subtotal"], a["vat_rate"], a["vat_amount"], a["total_amount"]) == ("300.00", "18.00", "54.00", "354.00")
    assert (a["is_estimate"], a["has_unknown"], a["overrun_cap"], a["add_vat"], a["net_amount"]) == (True, True, "100.00", True, None)
    c = ok(chg(client, w, net_amount="10.25", add_vat=True))
    assert (c["net_amount"], c["vat_amount"], c["additional_amount"], c["items"]) == ("10.25", "1.85", "12.10", None)
    old = ok(agr(client, w, total_amount="77.5"))
    assert (old["total_amount"], old["subtotal"], old["vat_amount"], old["vat_rate"], old["items"], old["overrun_cap"]) == ("77.50", "77.50", "0.00", None, None, None)
    listed = client.get(f"{API}/work-orders/{w['id']}/agreements", headers=hdr()).json()["items"]
    assert {x["id"] for x in listed} == {a["id"], old["id"]}


def test_legacy_rows_with_nulls_still_serialise(client, fake):
    w = open_wo(client)
    row = ok(agr(client, w, total_amount="5"))
    for k in ("items", "net_amount", "vat_rate", "subtotal", "vat_amount", "overrun_cap", "add_vat", "is_estimate", "has_unknown"):
        fake.tables["work_agreements"][0].pop(k)
    got = client.get(f"{API}/work-orders/{w['id']}/agreements", headers=hdr()).json()["items"][0]
    assert got["id"] == row["id"] and got["items"] is None and got["has_unknown"] is False
    fake.tables["work_agreements"][0]["status"] = "pending"
    assert view(client, link(client, w))["agreements"][0]["items"] is None


def test_vat_setting_is_read_only_for_professionals(client, fake):
    assert ok(client.get(f"{API}/settings/vat", headers=hdr()), 200) == {"vat_rate": "18.00"}
    fake.tables["app_settings"][0]["vat_rate"] = "17.5"
    assert ok(client.get(f"{API}/settings/vat", headers=hdr()), 200) == {"vat_rate": "17.50"}
    err(client.get(f"{API}/settings/vat"), 401, "unauthorized")
    for method in ("post", "put", "patch", "delete"):
        assert client.request(method.upper(), f"{API}/settings/vat", json={"vat_rate": "0"}, headers=hdr()).status_code == 405
    assert fake.tables["app_settings"][0]["vat_rate"] == "17.5"
    # the database refuses a professional's direct write as well (no grant)
    import asyncio
    sb = client.app.state.sb.for_user(hdr()["Authorization"][7:])
    with pytest.raises(Exception):
        asyncio.run(sb.update("app_settings", {"id": "eq.true"}, {"vat_rate": "0"}))
    assert fake.tables["app_settings"][0]["vat_rate"] == "17.5"


def test_professional_cannot_send_computed_fields_to_the_database(client, fake):
    # the API never sends them, and the fake (like the real grants) refuses them if something did
    import asyncio
    sb = client.app.state.sb.for_user(hdr()["Authorization"][7:])
    w = open_wo(client)
    for col in ("vat_rate", "subtotal", "vat_amount", "has_unknown"):
        with pytest.raises(Exception):
            asyncio.run(sb.insert("work_agreements", {"owner_id": A, "work_order_id": w["id"], "terms": "x", "net_amount": "1", col: "1"}))
    assert not fake.tables["work_agreements"]


# ---- patch: switching modes ----
def test_patch_switches_modes_by_nulling_the_others(client, fake):
    w = open_wo(client)
    c = ok(chg(client, w, items=[line("100")], add_vat=True))
    assert c["additional_amount"] == "118.00"
    patched = lambda **b: ok(client.patch(f"{API}/changes/{c['id']}", json=b, headers=hdr()), 200)
    out = patched(net_amount="50")  # items -> net
    assert (out["items"], out["net_amount"], out["additional_amount"], out["version"]) == (None, "50.00", "59.00", 2)
    out = patched(items=[line("10")])  # net -> items, VAT kept
    assert (out["net_amount"], out["additional_amount"]) == (None, "11.80")
    out = patched(additional_amount="40")  # back to one final sum: items and VAT go
    assert (out["items"], out["add_vat"], out["additional_amount"], out["vat_rate"]) == (None, False, "40.00", None)
    assert fake.log[-1][3] == {"additional_amount": "40.00", "items": None, "net_amount": None, "add_vat": False}
    out = patched(description="חדש")  # a text edit does not touch money
    assert out["additional_amount"] == "40.00" and "net_amount" not in fake.log[-1][3]
    for bad in ({"net_amount": "1", "items": [line()]}, {"additional_amount": "1", "net_amount": "1"}, {"additional_amount": "1", "add_vat": True},
                {"items": [line(None)]}, {"items": None}, {"net_amount": None}, {}):
        err(client.patch(f"{API}/changes/{c['id']}", json=bad, headers=hdr()), 422, "validation_error")
    err(client.patch(f"{API}/changes/{c['id']}", json={"add_vat": True}, headers=hdr()), 422, "validation_error")  # a single sum cannot carry VAT


def test_editing_lines_of_a_pending_change_voids_the_view(client, fake):
    w = open_wo(client)
    c = submit(client, "changes", ok(chg(client, w, items=[line("50")])))
    tok = link(client, w)
    item = view(client, tok)["changes"][0]
    ok(client.patch(f"{API}/changes/{c['id']}", json={"items": [line("60")]}, headers=hdr()), 200)
    assert decide(client, tok, "change_request", item).status_code == 404  # a draft is hidden from the customer
    assert fake.tables["change_requests"][0]["status"] == "draft"


# ---- portal ----
def pending_agreement(client):
    w = open_wo(client)
    a = submit(client, "agreements", ok(agr(client, w, items=ITEMS, add_vat=True, overrun_cap="100", is_estimate=True)))
    return w, a, link(client, w)


def test_portal_shows_every_line_and_the_cap(client, fake):
    w, a, tok = pending_agreement(client)
    item = view(client, tok)["agreements"][0]
    assert item["items"] == [{"kind": "part", "description": "ברז", "amount": "100.00"}, {"kind": "labor", "description": "עבודה", "amount": "200.00"}]
    assert (item["subtotal"], item["vat_rate"], item["vat_amount"], item["total_amount"], item["overrun_cap"]) == ("300.00", "18.00", "54.00", "354.00", "100.00")
    assert (item["is_estimate"], item["has_unknown"], item["add_vat"]) == (True, False, True)


@pytest.mark.parametrize("edit", [
    lambda r: r["items"][0].update(amount="100.01"), lambda r: r["items"][1].update(description="אחר"), lambda r: r["items"][0].update(kind="other"),
    lambda r: r["items"].append(line("1")), lambda r: r.update(overrun_cap=copy.copy(r["overrun_cap"]) + 1), lambda r: r.update(overrun_cap=None),
    lambda r: r.update(vat_rate=r["vat_rate"] + 1), lambda r: r.update(vat_amount=r["vat_amount"] + 1), lambda r: r.update(subtotal=r["subtotal"] + 1),
    lambda r: r.update(is_estimate=False), lambda r: r.update(has_unknown=True), lambda r: r.update(add_vat=False)])
def test_view_hash_covers_every_line_and_figure_and_a_stale_hash_is_refused(client, fake, edit):
    w, a, tok = pending_agreement(client)
    shown = view(client, tok)["agreements"][0]
    edit(fake.tables["work_agreements"][0])
    now = view(client, tok)["agreements"][0]
    assert now["view_hash"] != shown["view_hash"]
    err(decide(client, tok, "agreement", shown), 409, "view_changed")
    assert fake.tables["work_agreements"][0]["status"] == "pending" and not fake.tables["approvals"]


def test_change_hash_covers_lines(client, fake):
    w = open_wo(client)
    submit(client, "changes", ok(chg(client, w, items=[line("50")], add_vat=True)))
    tok = link(client, w)
    shown = view(client, tok)["changes"][0]
    assert shown["items"][0]["amount"] == "50.00" and shown["vat_amount"] == "9.00"
    fake.tables["change_requests"][0]["items"][0]["amount"] = "51.00"
    assert view(client, tok)["changes"][0]["view_hash"] != shown["view_hash"]
    err(decide(client, tok, "change_request", shown), 409, "view_changed")


def test_approval_creates_the_overrun_and_it_is_shown(client, fake):
    w, a, p, c1, tok = story(client)
    assert (p["agreement_id"], p["maximum_amount"], p["status"], p["permitted_scope"]) == (a["id"], "100.00", "approved", "חריגה שסוכמה בהערכה")
    v = view(client, tok)
    assert v["overrun"] == {"maximum": "100.00", "used": "59.00", "remaining": "41.00"}
    assert [(u["amount"], u["seen"], u["question"], u["description"]) for u in v["updates"]] == [("59.00", False, None, "תוספת")]
    assert v["agreed_total"] == "413.00"


def test_no_cap_no_overrun(client, fake):
    w = open_wo(client)
    a = submit(client, "agreements", ok(agr(client, w, net_amount="100")))
    tok = link(client, w)
    approve(client, tok, "agreement", a)
    assert view(client, tok)["overrun"] is None and view(client, tok)["updates"] == [] and not perms(client, w)


def test_rejected_agreement_creates_no_permission(client, fake):
    w, a, tok = pending_agreement(client)
    assert decide(client, tok, "agreement", view(client, tok)["agreements"][0], "rejected").status_code == 200
    assert not fake.tables["permissions"] and view(client, tok)["overrun"] is None


def test_e2e_story_354_413_590(client, fake):
    w = open_wo(client)
    a = ok(agr(client, w, items=ITEMS, add_vat=True, overrun_cap="100", is_estimate=True))
    assert a["total_amount"] == "354.00"
    submit(client, "agreements", a)
    tok = link(client, w)
    approve(client, tok, "agreement", a)
    assert summary(client, w)["agreed_total"] == "354.00" and view(client, tok)["agreed_total"] == "354.00"
    p = perms(client, w)[0]
    c1 = ok(chg(client, w, items=[line("50")], add_vat=True))
    assert c1["additional_amount"] == "59.00"
    assert ok(apply(client, c1, p), 200) == {"applied": True}
    s = summary(client, w)
    assert s["agreed_total"] == "413.00" and (s["permissions"][0]["used"], s["permissions"][0]["remaining"]) == ("59.00", "41.00")
    c2 = ok(chg(client, w, items=[line("150")], add_vat=True))
    assert c2["additional_amount"] == "177.00"
    assert ok(apply(client, c2, p), 200) == {"applied": False}  # 59 + 177 > 100
    assert fake.tables["change_requests"][1]["status"] == "draft" and summary(client, w)["agreed_total"] == "413.00"
    c3 = submit(client, "changes", ok(chg(client, w, net_amount="10")))
    c2 = submit(client, "changes", c2)
    v = view(client, tok)
    item = lambda cid: next(i for i in v["changes"] if i["id"] == cid)
    assert decide(client, tok, "change_request", item(c3["id"]), "rejected").status_code == 200
    assert summary(client, w)["agreed_total"] == "413.00"  # rejection leaves 413
    v = view(client, tok)
    assert decide(client, tok, "change_request", next(i for i in v["changes"] if i["id"] == c2["id"])).status_code == 200
    assert summary(client, w)["agreed_total"] == "590.00" and view(client, tok)["agreed_total"] == "590.00"
    assert view(client, tok)["overrun"]["used"] == "59.00"  # the approved one is not charged to the overrun
    assert len(fake.tables["customer_updates"]) == 1


def test_cumulative_usage_over_a_replacement_and_clamped_remaining(client, fake):
    w, a, p, c1, tok = story(client)
    a2 = submit(client, "agreements", ok(agr(client, w, items=ITEMS, add_vat=True, overrun_cap="150")))
    approve(client, link(client, w), "agreement", a2)  # a new link revokes the old one
    got = perms(client, w)
    assert sorted(x["status"] for x in got) == ["approved", "revoked"]
    p2 = next(x for x in got if x["status"] == "approved")
    s = summary(client, w)
    assert [(x["permission_id"], x["used"], x["remaining"]) for x in s["permissions"]] == [(p2["id"], "59.00", "91.00")]  # the revoked one is not shown
    big = ok(chg(client, w, net_amount="100"))  # 59 + 100 > 150 / 41 left of the old one is gone
    assert ok(apply(client, big, p2), 200) == {"applied": False}
    ok(apply(client, ok(chg(client, w, net_amount="91")), p2), 200)
    assert summary(client, w)["permissions"][0]["remaining"] == "0.00"
    fake.tables["permissions"][-1]["maximum_amount"] = fake.tables["permissions"][-1]["maximum_amount"] - 100  # never below zero
    assert summary(client, w)["permissions"][0]["remaining"] == "0.00"
    assert view(client, link(client, w))["overrun"]["remaining"] == "0.00"


# ---- customer updates ----
def test_seen_is_idempotent_and_never_an_approval(client, fake):
    w, a, p, c1, tok = story(client)
    uid = view(client, tok)["updates"][0]["id"]
    before = (fake.tables["change_requests"][0]["status"], len(fake.tables["approvals"]))
    for _ in range(2):
        r = client.post(f"{API}/portal/updates/{uid}/seen", headers=ptok(tok))
        assert r.status_code == 200 and r.json() == {"id": uid, "seen": True}
    first = fake.tables["customer_updates"][0]["seen_at"]
    assert first and [e["action"] for e in fake.tables["audit_log"]].count("update_seen") == 1
    client.post(f"{API}/portal/updates/{uid}/seen", headers=ptok(tok))
    assert fake.tables["customer_updates"][0]["seen_at"] == first  # not overwritten
    assert (fake.tables["change_requests"][0]["status"], len(fake.tables["approvals"])) == before
    assert view(client, tok)["updates"][0]["seen"] is True


def test_seen_race_loser_changes_nothing(client, fake):
    w, a, p, c1, tok = story(client)
    uid = view(client, tok)["updates"][0]["id"]
    fake.before_patch = lambda t, params: fake.tables["customer_updates"][0].update(seen_at="2026-01-01T00:00:00+00:00")
    assert client.post(f"{API}/portal/updates/{uid}/seen", headers=ptok(tok)).status_code == 200
    assert fake.tables["customer_updates"][0]["seen_at"] == "2026-01-01T00:00:00+00:00"
    assert "update_seen" not in [e["action"] for e in fake.tables["audit_log"]]


QUESTIONS = ["מה זה?", "<script>alert(1)</script> & \"x\"", "שורה\nשנייה\tטאב", "ש" * 1000, "א"]


@pytest.mark.parametrize("q", QUESTIONS)
def test_question_once_visible_as_an_event_and_no_status_change(client, fake, q):
    w, a, p, c1, tok = story(client)
    uid = view(client, tok)["updates"][0]["id"]
    r = client.post(f"{API}/portal/updates/{uid}/question", json={"question": q}, headers=ptok(tok))
    assert r.status_code == 200 and r.json() == {"id": uid, "asked": True}
    assert view(client, tok)["updates"][0]["question"] == q.strip()
    assert [e["description"] for e in fake.tables["work_events"] if e["event_type"] == "customer_communication"] == ["שאלת לקוח על עדכון: " + q.strip()]
    assert fake.tables["customer_updates"][0]["seen_at"] is None  # asking is not "seen"
    err(client.post(f"{API}/portal/updates/{uid}/question", json={"question": "שוב"}, headers=ptok(tok)), 409, "already_asked")
    assert view(client, tok)["updates"][0]["question"] == q.strip()
    assert fake.tables["change_requests"][0]["status"] == "pre_approved" and not fake.tables["approvals"][1:]
    assert "update_question" in [e["action"] for e in fake.tables["audit_log"]]


@pytest.mark.parametrize("body", [{}, {"question": ""}, {"question": "   "}, {"question": "x" * 1001}, {"question": "a\x00b"}, {"question": 5}, {"question": None},
                                  {"question": "x", "seen_at": "2020-01-01"}, {"question": "x", "id": "y"}])
def test_bad_question_refused(client, fake, body):
    w, a, p, c1, tok = story(client)
    uid = view(client, tok)["updates"][0]["id"]
    err(client.post(f"{API}/portal/updates/{uid}/question", json=body, headers=ptok(tok)), 422, "validation_error")
    assert fake.tables["customer_updates"][0]["question"] is None


def test_question_race_loser_is_409(client, fake):
    w, a, p, c1, tok = story(client)
    uid = view(client, tok)["updates"][0]["id"]
    fake.before_patch = lambda t, params: fake.tables["customer_updates"][0].update(question="קודמת")
    err(client.post(f"{API}/portal/updates/{uid}/question", json={"question": "אחרת"}, headers=ptok(tok)), 409, "already_asked")
    assert fake.tables["customer_updates"][0]["question"] == "קודמת"


def test_token_scoping_for_updates(client, fake):
    w, a, p, c1, tok = story(client)
    uid = view(client, tok)["updates"][0]["id"]
    other = open_wo(client)  # same owner, another work order
    tok2 = link(client, other)
    stranger = open_wo(client, B)
    tok3 = link(client, stranger, B)
    for t in (tok2, tok3):
        err(client.post(f"{API}/portal/updates/{uid}/seen", headers=ptok(t)), 404, "not_found")
        err(client.post(f"{API}/portal/updates/{uid}/question", json={"question": "x"}, headers=ptok(t)), 404, "not_found")
        assert view(client, t)["updates"] == []
    # unknown id, malformed id, no token, garbage token
    err(client.post(f"{API}/portal/updates/00000000-0000-4000-8000-000000000000/seen", headers=ptok(tok)), 404, "not_found")
    assert client.post(f"{API}/portal/updates/not-a-uuid/seen", headers=ptok(tok)).status_code == 422
    err(client.post(f"{API}/portal/updates/{uid}/seen"), 404, "not_found")
    err(client.post(f"{API}/portal/updates/{uid}/seen", headers=ptok("x" * 43)), 404, "not_found")
    assert fake.tables["customer_updates"][0]["seen_at"] is None and fake.tables["customer_updates"][0]["question"] is None


def test_revoked_and_expired_tokens_cannot_touch_updates(client, fake):
    w, a, p, c1, tok = story(client)
    uid = view(client, tok)["updates"][0]["id"]
    fake.tables["portal_tokens"][-1]["expires_at"] = "2020-01-01T00:00:00+00:00"
    err(client.post(f"{API}/portal/updates/{uid}/seen", headers=ptok(tok)), 404, "not_found")
    fake.tables["portal_tokens"][-1]["expires_at"] = "2099-01-01T00:00:00+00:00"
    assert client.delete(f"{API}/work-orders/{w['id']}/portal-link", headers=hdr()).status_code == 200
    err(client.post(f"{API}/portal/updates/{uid}/question", json={"question": "x"}, headers=ptok(tok)), 404, "not_found")
    assert fake.tables["customer_updates"][0]["seen_at"] is None


def test_updates_stay_visible_after_completion_and_are_rate_limited(make_client, fake):
    c = make_client(portal_rate_limit_per_minute=4)
    w, a, p, c1, tok = story(c)
    fake.tables["work_orders"][0]["status"] = "completed"
    uid = view(c, tok)["updates"][0]["id"]
    assert c.post(f"{API}/portal/updates/{uid}/seen", headers=ptok(tok)).status_code == 200
    err(c.post(f"{API}/portal/updates/{uid}/seen", headers=ptok(tok)), 429, "rate_limited")


def test_professional_lists_updates_own_only_paged(client, fake):
    w, a, p, c1, tok = story(client)
    uid = view(client, tok)["updates"][0]["id"]
    client.post(f"{API}/portal/updates/{uid}/question", json={"question": "שאלה"}, headers=ptok(tok))
    got = client.get(f"{API}/work-orders/{w['id']}/updates", headers=hdr()).json()
    assert got["limit"] == 50 and [(u["id"], u["question"]) for u in got["items"]] == [(uid, "שאלה")]
    assert set(got["items"][0]) == {"id", "change_request_id", "created_at", "seen_at", "question", "question_at"}
    assert client.get(f"{API}/work-orders/{w['id']}/updates?limit=1&offset=1", headers=hdr()).json()["items"] == []
    err(client.get(f"{API}/work-orders/{w['id']}/updates", headers=hdr(B)), 404, "not_found")
    own = open_wo(client, B)
    assert client.get(f"{API}/work-orders/{own['id']}/updates", headers=hdr(B)).json()["items"] == []
    err(client.get(f"{API}/work-orders/{w['id']}/updates"), 401, "unauthorized")
    for method in ("post", "put", "patch", "delete"):  # no client writes
        assert client.request(method.upper(), f"{API}/work-orders/{w['id']}/updates", json={}, headers=hdr()).status_code == 405


def test_a_question_event_is_authored_by_the_customer_not_the_professional(client, fake):
    w, a, p, c1, tok = story(client)
    uid = view(client, tok)["updates"][0]["id"]
    ev = {"event_type": "customer_communication", "description": "התקשרתי ללקוח", "source_type": "professional_confirmed"}
    ok(post(client, f"/work-orders/{w['id']}/events", ev), 201)
    client.post(f"{API}/portal/updates/{uid}/question", json={"question": "כמה זמן?"}, headers=ptok(tok))
    shown = [(e["author"], e["description"]) for e in view(client, tok)["events"] if e["event_type"] == "customer_communication"]
    assert ("professional", "התקשרתי ללקוח") in shown and ("customer", "שאלת לקוח על עדכון: כמה זמן?") in shown
    assert all(e["author"] == "system" for e in view(client, tok)["events"] if e["event_type"] in ("approval", "change"))
    mine = client.get(f"{API}/work-orders/{w['id']}/events", headers=hdr()).json()["items"]
    q = next(e for e in mine if e["description"].startswith("שאלת לקוח"))
    assert q["created_by"] is None and q["event_type"] == "customer_communication"
    assert next(e for e in mine if e["description"] == "התקשרתי ללקוח")["created_by"] == A


def test_shared_money_story_offline(client, fake):
    """The same flow the live test runs against DEV."""
    from tests.money_flow import money_story

    def check(r, status, step):
        assert r.status_code == status, f"{step}: expected {status}, got {r.status_code}"
        return r.json() if r.content else None

    w = open_wo(client)
    money_story(client, hdr(), hdr(B), w["id"], check)
