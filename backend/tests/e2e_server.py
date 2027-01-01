"""Offline server for the browser E2E (frontend/tests/e2e.mjs): the real app + the real static frontend on one free local port,
with the in-memory fake Supabase behind both the backend and, under /_sb, the Auth endpoints the pages call.

    python -m tests.e2e_server          # prints "READY http://127.0.0.1:<port>" and serves until killed

Control routes (/_ctl/...) exist only here, never in run_local.py."""
import hashlib
import os
import socket
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import json
from decimal import Decimal

import httpx
import uvicorn
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi import Request
from fastapi.responses import PlainTextResponse, Response

from app.api.terms import VERSION as TERMS_VERSION
from app.main import create_app
from app.services.live import Live
from app.services.push import b64e
from run_local import FRONTEND, mount_frontend
from tests.agent_helpers import Script, call, text
from tests.conftest import KEY, KID, jwk, settings
from tests.fake_supabase import FakeSupabase
from tests.helpers import asked_other_time

FIXTURES = FRONTEND / "tests" / "fixtures"


def seed(fake: FakeSupabase, sub: str) -> dict:
    """26 customers (two Danas), jobs spread over this year and last, approved agreements, a summary event, and appointments, all for one owner.
    Rows go in through the fake's own insert rules; only dates and statuses are then set directly (the database sets them by its own triggers)."""
    now = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    iso = lambda d: d.isoformat()
    mk = lambda table, **b: fake.post(table, "user", sub, {"owner_id": sub, **b})
    cust = lambda name, phone, addr: mk("customers", full_name=name, phone=phone, address=addr)
    for i in range(1, 24):
        cust(f"לקוח {i:02d}", f"050-000-{i:04d}", f"רחוב {i}, חיפה")
    dana, dana2, moshe = cust("דנה כהן", "050-123-4567", "הרצל 10, תל אביב"), cust("דנה לוי", "052-765-4321", "הנשיא 3, חיפה"), cust("משה לוי", "054-111-2222", "בן גוריון 5, חולון")

    def job(c, title, status, when, total=None, items=None, vat=False, summary=None, **extra):
        w = mk("work_orders", customer_id=c["id"], title=title, description=None, address=c["address"])
        w.update(status=status, opened_at=iso(when - timedelta(days=2)), created_at=iso(when - timedelta(days=30 if status == "completed" else 3)), completed_at=iso(when) if status == "completed" else None, **extra)
        if total:
            fake.tables["work_agreements"].append({"id": str(uuid.uuid4()), "owner_id": sub, "work_order_id": w["id"], "status": "approved", "total_amount": Decimal(total),
                                                   "terms": "תנאים", "items": items, "version": 1, "created_at": iso(when - timedelta(days=1)), "add_vat": vat,
                                                   "vat_rate": Decimal("18.00") if vat else None, "subtotal": Decimal(total) if not vat else Decimal("300.00"),
                                                   "vat_amount": Decimal("54.00") if vat else None, "has_unknown": False, "is_estimate": False, "currency": "ILS"})
        if summary:
            fake.event({"owner_id": sub, "work_order_id": w["id"]}, "completion_summary", summary, "professional_confirmed", None)
        return w

    y = now.year
    items = [{"kind": "part", "description": "חלק", "amount": Decimal("100.00")}, {"kind": "labor", "description": "עבודה", "amount": Decimal("200.00")}]
    cur = job(dana, "נזילה מתחת לכיור", "in_progress", now, "354.00", items, True)  # the newest job: the card's "current" one (the newest that is not closed)
    fake.tables["change_requests"].append({"id": str(uuid.uuid4()), "owner_id": sub, "work_order_id": cur["id"], "description": "החלפת צינור", "additional_amount": Decimal("59.00"),
                                           "status": "approved", "version": 1, "covered_by_permission_id": None, "additional_time": None, "created_at": iso(now - timedelta(days=3)), "updated_at": iso(now - timedelta(days=3))})
    job(dana, "החלפת ברז", "completed", datetime(y, 1, 2, 10, 0, tzinfo=timezone.utc), "1180.00", summary="הוחלף ברז")
    job(dana, "פתיחת סתימה", "completed", datetime(y - 1, 6, 1, 10, 0, tzinfo=timezone.utc), "500.00")
    month = job(dana, "תיקון דוד", "completed", datetime(now.year, now.month, 1, 8, 0, tzinfo=timezone.utc), "250.00")
    job(moshe, "החלפת סיפון", "completed", now - timedelta(days=30), "400.00", summary="החלפתי סיפון וצינור, בדקתי, אין נזילה")
    job(moshe, "ברז ישן", "completed", datetime(y - 1, 3, 3, 10, 0, tzinfo=timezone.utc), "300.00")

    def appt(w, kind, start, status, **extra):
        a = fake.post("appointments", "user", sub, {"owner_id": sub, "work_order_id": w["id"], "kind": kind, "starts_at": iso(start)})
        a.update(status=status, confirmed_starts_at=iso(start) if status == "confirmed" else None, **extra)
        return a

    appts = [appt(cur, "work", now + timedelta(hours=1), "confirmed"),  # today (unless the clock is within the hour of midnight)
             appt(cur, "diagnosis", now + timedelta(days=2), "proposed"),  # waits for the customer
             appt(cur, "work", (now + timedelta(days=3)).replace(hour=9, minute=0), "confirmed"),  # the 30-minute rule
             appt(cur, "work", (now + timedelta(days=4)).replace(hour=9, minute=0), "confirmed")]  # to cancel
    return {"customers": len(fake.tables["customers"]), "dana": dana["id"], "dana2": dana2["id"], "moshe": moshe["id"], "current": cur["id"], "month_job": month["id"],
            "appts": [{"id": a["id"], "starts_at": a["starts_at"]} for a in appts]}


def build(port: int):
    fake = FakeSupabase(KEY.public_key(), KID)
    fake.jwks_keys = [jwk(KEY, KID)]
    fake.signing_key = KEY
    pushed: list[str] = []  # E2E_PUSH: real Web Push with throwaway keys; the push service is recorded, never reached
    push_keys = {}
    if os.getenv("E2E_PUSH"):
        k = ec.generate_private_key(ec.SECP256R1())
        push_keys = {"vapid_private_key": b64e(k.private_numbers().private_value.to_bytes(32, "big")), "vapid_subject": "mailto:e2e@example.test",
                     "vapid_public_key": b64e(k.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)),
                     "portal_rate_limit_per_minute": 100_000}  # the customer run sends hundreds a minute from one address; the real limit has its own tests
    live_on = bool(os.getenv("E2E_LIVE"))  # frontend/tests/live.e2e.mjs: the conversation with a scripted provider
    s = settings(rate_limit_per_minute=100_000, customer_email=True, **push_keys, **({"live_voice": True, "openai_api_key": "sk-e2e-fake"} if live_on else {}))  # one browser session makes hundreds of calls a minute; the real default (120) is covered by its own tests
    app = create_app(s, fake.transport())
    if push_keys:
        async def push_service(req: httpx.Request):
            pushed.append(str(req.url))
            return httpx.Response(201)
        app.state.push.http = httpx.AsyncClient(transport=httpx.MockTransport(push_service))
    for lim in app.state.ai_limiters: lim.limit = 10**6  # the browser run sends far more than 10 sentences a minute
    for lim in app.state.field_text_limiters: lim.limit = 10**6  # the same for the field-text and search routes
    provider = {"status": 201, "creates": 0, "closes": 0}
    script = Script()
    if live_on:
        async def openai(req: httpx.Request):
            provider["creates"] += 1
            if provider["status"] == 0:
                raise httpx.ReadTimeout("scripted")
            return httpx.Response(provider["status"], json={"session": {"id": f"live_{provider['creates']}"}, "transport": {"type": "webrtc", "sdp": "v=0\r\ns=fake\r\n"}})

        async def close(key, sid):
            provider["closes"] += 1
            return True
        app.state.live = Live("sk-e2e-fake", "gpt-live-1.2", "meridian", 600, httpx.AsyncClient(transport=httpx.MockTransport(openai)), ws_close=close)
        for lim in [*app.state.live_limiters, *app.state.agent_limiters]:
            lim.limit = 10**6
        app.state.agent_model = script  # the understanding is scripted too: POST /_ctl/agent
    mount_frontend(app, s, supabase_url=f"http://127.0.0.1:{port}/_sb", extra={"/fixtures": FIXTURES})

    @app.api_route("/_sb/{path:path}", methods=["GET", "POST", "PUT", "DELETE"], include_in_schema=False)
    async def sb(path: str, request: Request):
        r = httpx.Request(request.method, f"{s.supabase_url}/{path}", params=request.query_params, headers=request.headers.raw, content=await request.body())
        out = fake.handle(r)
        return Response(out.content, status_code=out.status_code, media_type=out.headers.get("content-type"))

    @app.post("/_ctl/agent", include_in_schema=False)
    async def agent_steps(request: Request):
        """The next answers of the scripted understanding model: a list of steps, each a list of {"name", "args"} or {"text"}."""
        script.steps = [[call(o["name"], **o["args"]) if "name" in o else text(o["text"]) for o in step] for step in await request.json()]
        return PlainTextResponse("ok")

    @app.get("/_ctl/{what}/{value}", include_in_schema=False)
    async def ctl(what: str, value: str):
        if what == "ttl":
            fake.token_ttl = int(value)
        elif what == "adduser":  # an invited account (the owner invites from the Supabase dashboard; there is no public signup): "email|password|confirmed|terms accepted"
            email, pw, *flags = value.split("|")
            uid = str(uuid.uuid4())
            fake.users[email.lower()] = {"id": uid, "password": pw, "confirmed": (flags[0] if flags else "1") == "1"}
            if (flags[1] if len(flags) > 1 else "1") == "1":
                fake.tables["terms_acceptances"].append({"owner_id": uid, "version": TERMS_VERSION, "accepted_at": datetime.now(timezone.utc).isoformat()})
        elif what == "autoconfirm":
            fake.autoconfirm = value == "1"
        elif what == "confirm":  # confirm every account (the e-mail link was clicked)
            for u in fake.users.values():
                u["confirmed"] = True
        elif what == "mint":  # a session token for the e-mail: what the recovery link would carry
            return PlainTextResponse(fake.mint(value)["access_token"])
        elif what == "seed":
            u = fake.users.get(value)
            return PlainTextResponse(json.dumps(seed(fake, u["id"])) if u else "no such user", status_code=200 if u else 404)
        elif what == "past":  # a confirmed visit that started two hours ago on this work order (the API refuses a past start)
            w = fake.by_id("work_orders", value)
            t = datetime.now(timezone.utc).replace(second=0, microsecond=0)
            a = fake.post("appointments", "user", w["owner_id"], {"owner_id": w["owner_id"], "work_order_id": value, "kind": "work", "starts_at": (t + timedelta(hours=1)).isoformat()})
            a.update(status="confirmed", starts_at=(t - timedelta(hours=2 + len([x for x in fake.tables["appointments"] if x["work_order_id"] == value]))).isoformat())
        elif what == "asked":  # a request for another time as the portal wrote it before 1.1.2027 (it takes no new ones): "appointment|when"
            appt, when = value.split("|")
            asked_other_time(fake, appt, when, "בבוקר בבקשה")
        elif what == "expire":  # every portal link of this work order has expired a minute ago
            for t in fake.tables["portal_tokens"]:
                if t["work_order_id"] == value:
                    t["expires_at"] = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
        elif what == "stoptoken":  # a removal link as a sent message would carry it
            fake.unsubscribe_tokens[hashlib.sha256(value.encode()).hexdigest()] = ("sms", "e2e-" + value)
        elif what == "skipped":  # every appointment has a customer message that was not sent, for this reason
            for a in fake.tables["appointments"]:
                fake._add_reminder(a, "customer", "sms", "changed", datetime.now(timezone.utc))
            for r in fake.tables["reminders"]:
                r.update(status="skipped", error_code=value)
            for a in fake.tables["appointments"]:  # and a waiting text message to the professional
                fake._add_reminder(a, "professional", "sms", "changed", datetime.now(timezone.utc))
        elif what == "profile":  # a ready profile for the e-mail's account
            u = fake.users[value]
            fake.tables["profiles"].append({"id": u["id"], "notifications": False, "full_name": "יוסי בדוי", "phone": None, "business_name": None, "vat_mode": "add", "diagnosis_enabled": False,
                                            "created_at": "2026-01-01T00:00:00+00:00", "updated_at": "2026-01-01T00:00:00+00:00"})
        elif what == "live":  # "status:429" / "max:40" script the provider; "seen" reports what reached it
            key, _, n = value.partition(":")
            if key == "status":
                provider["status"] = int(n)
            elif key == "max":
                app.state.live.max_seconds = int(n)
            return PlainTextResponse(json.dumps(provider))
        elif what == "count":  # rows in a table: "nothing is saved before נכון"
            return PlainTextResponse(str(len(fake.tables[value])))
        elif what == "statuses":
            return PlainTextResponse(",".join(r["status"] for r in fake.tables[value]))
        elif what == "pushed":  # the push endpoints the server posted to (the payload is encrypted)
            return PlainTextResponse(json.dumps(pushed))
        elif what == "calls":
            return PlainTextResponse("\n".join(f"{m} {p} {q}" for m, p, q in fake.auth_log))
        return PlainTextResponse("ok")

    return app


def main() -> None:
    with socket.socket() as sk:
        sk.bind(("127.0.0.1", 0))
        port = sk.getsockname()[1]
    print(f"READY http://127.0.0.1:{port}", flush=True)
    uvicorn.run(build(port), host="127.0.0.1", port=port, log_level="warning")


if __name__ == "__main__":
    main()
    sys.exit(0)
