"""The itemised bill: professional route and the portal's `bill`, built by one server function."""
from datetime import datetime, timedelta, timezone

from tests.appointment_flow import z
from tests.conftest import B, hdr
from tests.helpers import API, decide, link, mk, open_wo, post, ptok, submit, view
from tests.test_auth import err

ITEMS = [{"kind": "part", "description": "ברז", "amount": "100.00"}, {"kind": "labor", "description": "עבודה", "amount": "200"}]


def bill(client, w, who=None):
    r = client.get(f"{API}/work-orders/{w['id']}/bill", headers=hdr(*([who] if who else [])))
    assert r.status_code == 200, r.text
    return r.json()


def same(client, w, tok):
    """The portal's bill is the professional's bill, and its total is the agreed total of the summary."""
    b = bill(client, w)
    v = view(client, tok)
    assert v["bill"] == b
    assert b["total"] == client.get(f"{API}/work-orders/{w['id']}/summary", headers=hdr()).json()["agreed_total"] == v["agreed_total"]
    return b


def estimate(client, w, **over):
    body = {"items": ITEMS, "add_vat": True, "is_estimate": True, "overrun_cap": "100", "terms": "הערכה", **over}
    ag = post(client, f"/work-orders/{w['id']}/agreements", body).json()
    submit(client, "agreements", ag)
    tok = link(client, w)
    assert decide(client, tok, "agreement", view(client, tok)["agreements"][-1]).status_code == 200
    perms = client.get(f"{API}/work-orders/{w['id']}/permissions", headers=hdr()).json()["items"]
    return tok, next((p for p in perms if p["agreement_id"] == ag["id"]), None)


def pre_approved(client, w, perm, amount="50"):
    ch = post(client, f"/work-orders/{w['id']}/changes", {"description": "צינור", "net_amount": amount, "add_vat": True}).json()
    r = post(client, f"/changes/{ch['id']}/apply-permission", {"permission_id": perm["id"], "version": ch["version"], "scope_confirmed": True})
    assert r.status_code == 200 and r.json() == {"applied": True}, r.text


def asked(client, w, tok, items, decision="approved"):
    ch = post(client, f"/work-orders/{w['id']}/changes", {"description": "מעבר", "items": items, "add_vat": True}).json()
    submit(client, "changes", ch)
    item = next(i for i in view(client, tok)["changes"] if i["id"] == ch["id"])
    assert decide(client, tok, "change_request", item, decision).status_code == 200


OVER = [{"kind": "labor", "description": "עבודה", "amount": "150"}]  # 150 + 18% = 177


def test_story_590_approved(client):
    w = open_wo(client)
    tok, perm = estimate(client, w)
    pre_approved(client, w, perm)  # 59.00 within the agreed overrun
    asked(client, w, tok, OVER)
    b = same(client, w, tok)
    assert b["lines"] == [{"kind": "part", "description": "ברז", "amount": "100.00"}, {"kind": "labor", "description": "עבודה", "amount": "200.00"}]
    assert b["vat"] == {"rate": "18.00", "amount": "54.00"} and b["estimate_total"] == "354.00" and b["total"] == "590.00"
    assert [(c["amount"], c["basis"]) for c in b["changes"]] == [("59.00", "within_overrun"), ("177.00", "approved")]
    assert all(c["decided_at"] for c in b["changes"])
    assert b["visit_fee"] is None and b["summary_text"] is None and b["partial"] is False


def test_story_413_rejected_is_listed_not_summed(client):
    w = open_wo(client)
    tok, perm = estimate(client, w)
    pre_approved(client, w, perm)
    asked(client, w, tok, OVER, "rejected")
    b = same(client, w, tok)
    assert b["total"] == "413.00" and b["estimate_total"] == "354.00"
    assert [(c["amount"], c["basis"]) for c in b["changes"]] == [("59.00", "within_overrun"), ("177.00", "rejected")]


def test_pending_change_is_listed_not_summed_and_drafts_are_not_listed(client):
    w = open_wo(client)
    tok, _ = estimate(client, w)
    ch = post(client, f"/work-orders/{w['id']}/changes", {"description": "טיוטה", "net_amount": "10"}).json()
    assert bill(client, w)["changes"] == []  # a draft is not billed
    submit(client, "changes", ch)
    b = same(client, w, tok)
    assert [(c["basis"], c["decided_at"]) for c in b["changes"]] == [("pending", None)] and b["total"] == "354.00"


def test_no_agreement_means_no_lines_and_zero(client):
    w = open_wo(client)
    b = bill(client, w)
    assert (b["lines"], b["vat"], b["estimate_total"], b["total"], b["changes"], b["partial"]) == ([], None, None, "0.00", [], False)
    assert view(client, link(client, w))["bill"] == b  # shown from the start, not only at completion


def test_legacy_agreement_without_items_is_one_line(client):
    w = open_wo(client)
    submit(client, "agreements", mk(client, w, "agreements"))  # total_amount 1000.00 and terms; no items, no VAT
    tok = link(client, w)
    assert decide(client, tok, "agreement", view(client, tok)["agreements"][0]).status_code == 200
    b = same(client, w, tok)
    assert b["lines"] == [{"kind": "other", "description": "תנאים <b>מלאים</b>", "amount": "1000.00"}]  # data, never markup
    assert b["vat"] is None and b["estimate_total"] == "1000.00" and b["total"] == "1000.00"


def test_partial_estimate_has_an_unknown_line(client):
    w = open_wo(client)
    tok, _ = estimate(client, w, items=[ITEMS[0], {"kind": "part", "description": "חלק", "amount": None}], overrun_cap=None)
    b = same(client, w, tok)
    assert b["partial"] is True and b["lines"][1] == {"kind": "part", "description": "חלק", "amount": None}
    assert b["estimate_total"] == "118.00"


def visit(client, w, **over):
    at = datetime.now(timezone.utc).replace(second=0, microsecond=0) + timedelta(days=3)
    r = post(client, f"/work-orders/{w['id']}/appointments", {"kind": "diagnosis", "starts_at": z(at), "net_amount": "100", "add_vat": True, **over})
    assert r.status_code == 201, r.text
    return r.json()


def confirm(client, tok, ap):
    it = next(i for i in view(client, tok)["appointments"] if i["id"] == ap["id"])
    r = client.post(f"{API}/portal/appointments/{ap['id']}/response", headers=ptok(tok),
                    json={"version": it["version"], "view_hash": it["view_hash"], "response": "confirm"})
    assert r.status_code == 200, r.text


def test_visit_fee_is_separate_and_only_while_confirmed(client):
    w = open_wo(client)
    tok, _ = estimate(client, w)
    ap = visit(client, w)
    assert bill(client, w)["visit_fee"] is None  # proposed: not owed yet
    confirm(client, tok, ap)
    b = same(client, w, tok)
    assert b["visit_fee"] == {"amount": "118.00", "net": "100.00", "vat_rate": "18.00", "vat_amount": "18.00", "vat_included": True, "note": "separate"}
    assert b["total"] == "354.00"  # never added to the agreed total
    assert post(client, f"/appointments/{ap['id']}/cancel", {"version": 2}).status_code == 200
    assert same(client, w, tok)["visit_fee"] is None


def test_visit_without_a_fee_gives_no_fee(client):
    w = open_wo(client)
    tok = link(client, w)
    confirm(client, tok, visit(client, w, net_amount=None, add_vat=False))
    assert same(client, w, tok)["visit_fee"] is None


def test_summary_text_is_the_latest_completion_summary(client):
    w = open_wo(client)
    tok, _ = estimate(client, w)
    assert post(client, f"/work-orders/{w['id']}/complete").status_code == 200
    for text in ("סיכום ראשון", "סיכום <i>אחרון</i>"):
        assert post(client, f"/work-orders/{w['id']}/completion-summary", {"text": text}).status_code == 201
    assert same(client, w, tok)["summary_text"] == "סיכום <i>אחרון</i>"


def test_isolation_and_token_scope(client):
    w1, w2 = open_wo(client), open_wo(client)
    t1, _ = estimate(client, w1)
    t2, _ = estimate(client, w2, items=[{"kind": "part", "description": "אחר", "amount": "10"}], add_vat=False, overrun_cap=None)
    assert view(client, t1)["bill"]["total"] == "354.00" and view(client, t2)["bill"]["total"] == "10.00"
    assert [x["description"] for x in view(client, t2)["bill"]["lines"]] == ["אחר"]
    err(client.get(f"{API}/work-orders/{w1['id']}/bill", headers=hdr(B)), 404, "not_found")
    assert client.get(f"{API}/work-orders/{w1['id']}/bill").status_code == 401
    assert client.get(f"{API}/work-orders/{w1['id']}/bill", headers=ptok(t1)).status_code == 401  # a portal token is not a login
