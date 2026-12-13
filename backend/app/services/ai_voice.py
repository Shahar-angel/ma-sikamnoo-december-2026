"""Voice (round 5) on top of the AI tasks: the engine parses the spoken text; everything that decides something (the customer search,
the 30-minute rule, the overrun check, the prefill for the normal routes) is computed here from the database's own rules.
Every function is a proposal helper: nothing here writes."""
import re
import unicodedata
from datetime import datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from uuid import UUID

from app.agents import hebrew as H  # a pure helper; services may use the agents, never the reverse
from app.agents.hebrew import to_local
from app.core.errors import NOT_FOUND, AppError
from app.models.ai import AiTask
from app.schemas.profile import ProfileIn
from app.services.wrap import profile_flags
from app.services.ics import ts
from app.services.summary import CENT, d as dec, load_rows, summarize
from app.services.supabase import Supabase

DISCLAIMER = "הצעה בלבד. בעל המקצוע מחליט ומאשר."
CONFIRMED_WITHIN = timedelta(minutes=30)  # the database's rule (appointment_rules): up to 30 minutes after the time the customer last confirmed


class Ask(Exception):
    """Raised by an enrich step: the proposal cannot be made yet; the one question is args[0]."""


def now() -> datetime:
    return datetime.now(timezone.utc)  # one place, so tests can fix the clock


def stamp(utc: datetime) -> str:
    return utc.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:00Z")


def local(utc: datetime) -> str:
    return to_local(utc).strftime("%d.%m.%Y %H:%M")


async def find_rows(sb: Supabase, query: str, limit: int) -> list[dict]:
    """The professional's own customers (the search function runs as the user, under RLS). The text is one bound argument.
    Tolerant: the whole text first; else each word alone (filler words dropped, then without a ה/ו/ב/ל/מ/ש prefix), the customers that match more words first."""
    q = "".join(ch for ch in query if unicodedata.category(ch) != "Cc").strip()[:60]
    if len(q) < 2:
        return []
    rows = await sb.rpc_rows("search_customers", {"p_q": q})
    if rows:
        return rows[:limit]
    seen: dict[str, dict] = {}
    score: dict[str, int] = {}
    for t in H.query_terms(q)[:5]:
        ids: set[str] = set()
        for cands in ([t] if t != q else [], H.term_variants(t)[1:]):  # the word as said; only when it found nobody, the word without its prefix
            for cand in [c for c in cands if len(c) >= 2] if not ids else []:
                for r in await sb.rpc_rows("search_customers", {"p_q": cand}):
                    seen.setdefault(r["id"], r); ids.add(r["id"])
        for i in ids:
            score[i] = score.get(i, 0) + 1
    best = max(score.values(), default=0)
    keep = [r for r in seen.values() if best < 2 or score[r["id"]] == best]  # someone matches several words: only those; else everyone who matched one
    return sorted(keep, key=lambda r: -score[r["id"]])[:limit]  # stable: the database's order within the same score


async def find_customers(sb: Supabase, query: str, limit: int) -> list[dict]:
    return [{"id": r["id"], "full_name": r["full_name"], "address": r["address"]} for r in await find_rows(sb, query, limit)]  # only what the choice needs


VAT_WORDS = re.compile(r"מע[\"״]?מ")


def apply_profile(data: dict, flags: dict) -> dict:
    """The professional's saved switches beat a default the engines made up (they cannot see the profile):
    an exempt dealer gets no VAT unless the text says "מע"מ"; with diagnosis visits switched off, none is proposed."""
    if flags["vat_mode"] == "exempt" and not VAT_WORDS.search(data["description"]["value"] or ""):
        diag = data.get("diagnosis")
        data = {**data, "add_vat": False, "add_vat_source": "ai_inference", "diagnosis": {**diag, "add_vat": False} if diag else None}
    if not flags["diagnosis_enabled"]:
        asked = "אבחון" in (data.get("question") or "")
        data = {**data, "diagnosis": None, "visit_kind": None if data.get("visit_kind") == "diagnosis" else data.get("visit_kind"), "question": None if asked else data.get("question")}
    return data


async def enrich_propose(sb: Supabase, data: dict) -> dict:
    data = apply_profile(data, await profile_flags(sb))
    name, phone = data["customer_name"]["value"], data["customer_phone"]["value"]
    hits: dict[str, dict] = {}
    for q in (name, phone):
        for h in await find_customers(sb, q, 3) if q else []:
            hits.setdefault(h["id"], h)
    matches = list(hits.values())[:3]  # suggestions only: nothing is chosen for the professional
    q = "מי הלקוח?" if not name else "לקוחה חדשה?" if not matches else "מי מהן?" if len(matches) > 1 else None
    return {**data, "customer_matches": matches, "question": data.get("question") or q}


async def enrich_lookup(sb: Supabase, data: dict) -> dict:
    found = await find_customers(sb, data["query"], 5)
    if not found:
        raise Ask(f"לא מצאתי לקוח בשם {data['query']}" if sum(ch.isdigit() for ch in data["query"]) <= len(data["query"]) // 2 else "לא מצאתי לקוח עם הטלפון הזה")
    q = data["query"]
    return {**data, "query": "לפי טלפון" if sum(ch.isdigit() for ch in q) > len(q) // 2 else q, "candidates": found, "question": "מי מהן?" if len(found) > 1 else None}


async def enrich_visit(sb: Supabase, data: dict) -> dict:
    if data["kind"] == "diagnosis" and not (await profile_flags(sb))["diagnosis_enabled"]:
        raise Ask("ביקורי אבחון כבויים בפרופיל. אפשר לקבוע ביקור לעבודה")
    at = datetime.fromisoformat(data["starts_at"].replace("Z", "+00:00"))
    if not now() < at <= now() + timedelta(days=730):
        raise Ask("המועד חייב להיות בעתיד, עד שנתיים קדימה. מתי?")
    found = await find_customers(sb, data["query"], 5)
    if not found:
        raise Ask("לא מצאתי לקוח בשם הזה. אפשר לנסות שם אחר או טלפון")
    return {**data, "candidates": found, "question": "מי מהם?" if len(found) > 1 else None}


def expected_status(appt: dict, new_start: datetime) -> str:
    """The database's rule, for the proposal only (the database decides when it is applied): a delay stays confirmed when it is within
    30 minutes after the time the customer last confirmed, however many steps it took."""
    confirmed = appt["confirmed_starts_at"]
    ok = appt["status"] == "confirmed" and confirmed is not None and ts(confirmed) <= new_start <= ts(confirmed) + CONFIRMED_WITHIN
    return "stays_confirmed" if ok else "needs_customer_approval"


def reschedule_enricher(appt: dict):
    async def enrich(data: dict) -> dict:
        cur, delay = ts(appt["starts_at"]), data.get("delay_minutes")
        new = cur + timedelta(minutes=delay) if delay else ts(data["starts_at"])
        if new == cur:
            raise Ask("המועד החדש זהה למועד הנוכחי. למתי להזיז?")
        if not now() < new <= now() + timedelta(days=730):
            raise Ask("המועד חייב להיות בעתיד, עד שנתיים קדימה. למתי להזיז?")
        exp = expected_status(appt, new)
        why = ("המועד החדש בתוך 30 דקות מהמועד שהלקוח אישר: הפגישה נשארת מאושרת" if exp == "stays_confirmed"
               else "המועד החדש מוקדם, או יותר מ-30 דקות אחרי המועד שהלקוח אישר: צריך אישור של הלקוח")
        return {"appointment_id": appt["id"], "starts_at": stamp(new), "local": local(new), "delay_minutes": delay, "version": appt["version"], "expected": exp,
                "reasons": [{"text": why, "source": "ai_inference"}], "disclaimer": DISCLAIMER}
    return enrich


def remaining_overrun(perms: list[dict], counted: list[dict]) -> tuple[Decimal | None, str | None]:
    """What is left of the overrun agreed with the customer (the approved permission that came with the agreement), as the summary counts it."""
    linked = {p["id"] for p in perms if p.get("agreement_id") and p["status"] == "approved"}
    left = [p for p in counted if p["permission_id"] in linked]
    return (left[0]["remaining"], left[0]["permission_id"]) if left else (None, None)


def change_enricher(sb: Supabase, wo_id: UUID):
    async def enrich(data: dict) -> dict:  # the reads happen here, inside the task: a failure is a failed task
        rows = await sb.select("app_settings", {"select": "vat_rate"})
        if not rows:
            raise NOT_FOUND
        rate = dec(rows[0]["vat_rate"])
        agreement, changes, perms = await load_rows(sb, wo_id)
        remaining, perm_id = remaining_overrun(perms, summarize(agreement, changes, perms)["permissions"])
        net = dec(data["net_amount"]) if data["net_amount"] else sum((dec(i["amount"]) for i in data["items"] if i["amount"] is not None), Decimal(0))
        gross = (net * (1 + rate / 100) if data["add_vat"] else net).quantize(CENT, ROUND_HALF_UP)  # rounded as the database does
        within = remaining is not None and gross <= remaining
        if within:
            why = f"הסכום כולל מע\"מ {gross} ₪, בתוך החריגה שנשארה ({remaining} ₪)"
        elif remaining is not None:
            why = f"הסכום כולל מע\"מ {gross} ₪ מעל החריגה שנשארה ({remaining} ₪): נדרש אישור הלקוח"
        else:
            why = "אין חריגה מוסכמת לעבודה זו: נדרש אישור הלקוח"
        return {**data, "vat_rate": str(rate.quantize(CENT)), "gross_total": str(gross),
                "overrun_remaining": None if remaining is None else str(remaining.quantize(CENT)),
                "permission_id": perm_id if within else None, "suggestion": "within_overrun" if within else "needs_approval",
                "reasons": [{"text": why, "source": "ai_inference"}], "disclaimer": DISCLAIMER}
    return enrich


def _item(i: dict) -> dict:
    return {"kind": i["kind"], "description": i["description"], "amount": i["amount"]}


def prefill(task_type: str, d: dict, customer_id: UUID | None) -> dict | None:
    """The request body of the normal route. Nothing is created here; the route validates it again."""
    if task_type == AiTask.propose_work_order:  # customers and work orders create: the frontend maps the five fields
        return {**{k: d[k]["value"] for k in ("title", "description", "address", "customer_name", "customer_phone")},
                "items": [_item(i) for i in d.get("items", [])], "add_vat": d.get("add_vat", False), "add_vat_source": d.get("add_vat_source", "ai_inference")}  # the visit is in the task data; the frontend creates it through its own route
    if task_type == AiTask.estimate:  # POST /work-orders/{id}/agreements
        cap = d["overrun_cap"]
        return {"items": [_item(i) for i in d["items"]], "add_vat": d["add_vat"], "is_estimate": True, **({"overrun_cap": cap} if cap else {}),
                "terms": "הערכת מחיר." + (f" חריגה עד {cap} ₪ מאושרת מראש." if cap else "")}
    if task_type == AiTask.change:  # POST /work-orders/{id}/changes
        money = {"items": [_item(i) for i in d["items"]]} if d["items"] else {"net_amount": d["net_amount"]}
        return {"description": d["description"], **money, "add_vat": d["add_vat"]}
    if task_type == AiTask.reschedule:  # POST /appointments/{id}/reschedule; a version that moved on makes the route answer 409
        return {"appointment_id": d["appointment_id"], "version": d["version"], "starts_at": d["starts_at"]}
    if task_type == AiTask.completion:  # POST /work-orders/{id}/completion-summary
        return {"text": d["text"]}
    if task_type == AiTask.lookup:  # GET /customers/{id}/summary, or /history (a period sum and the last job read it too)
        ids = [c["id"] for c in d["candidates"]]
        pick = str(customer_id) if customer_id else ids[0] if len(ids) == 1 else None
        if pick not in ids:
            raise AppError(422, "choose_customer", "בחרו את אחד הלקוחות שהוצעו")
        intent = d.get("intent", "status")
        return {"customer_id": pick, "view": {"status": "summary", "last_job": "last_job"}.get(intent, "history"), **{k: v for k, v in (d.get("period") or {}).items() if k in ("from", "to")}}
    if task_type == AiTask.visit:  # POST /work-orders/{id}/appointments of the customer's current job (the frontend finds it)
        ids = [c["id"] for c in d["candidates"]]
        pick = str(customer_id) if customer_id else ids[0] if len(ids) == 1 else None
        if pick not in ids:
            raise AppError(422, "choose_customer", "בחרו את אחד הלקוחות שהוצעו")
        return {"customer_id": pick, "kind": d["kind"], "starts_at": d["starts_at"]}
    if task_type == AiTask.profile:  # PUT /profile replaces the whole row, so only the said fields are here: the frontend merges them into the saved profile
        said = {k: d[k]["value"] for k in ("full_name", "business_name", "phone") if d[k]["value"]}
        if d.get("diagnosis_enabled") is not None:
            said["diagnosis_enabled"] = d["diagnosis_enabled"]
        ProfileIn.model_validate({"full_name": "x", **said})  # the route's own rules, so a bad phone is refused at confirm (422), before anything is marked
        return said
    return None
