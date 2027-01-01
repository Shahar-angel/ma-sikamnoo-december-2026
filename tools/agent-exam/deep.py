"""The agent's deep exam: whole conversations, scored by what ended up in the database. The people are made up.

    python tools/agent-exam/deep.py                                   offline: a scripted model and person; proves the harness and the server
    python tools/agent-exam/deep.py --real --max-usd 5 --out f.txt    the real model hears the fixed conversations
    python tools/agent-exam/deep.py --real --max-usd 10 --mode sim    a second model plays the professional (--seed repeats a run)

--only takes action names, mission ids or situation numbers (S12), with commas. A real run reads OPENAI_API_KEY from this process's
environment and stops at --max-usd, counting both models. Directives inside a conversation:
    @press  @press? (only if a card is ready)  @press-twice  @press-old (the card as first drawn)  @new-call  @screen:job:roof
    @customer:approve:paint  @set:ml.phone=050-...  @type:starts_at=2027-01-07T11:00  @write-fail  @write-ok  @model-timeout
"""
import argparse
import dataclasses
import asyncio
import json
import logging
import os
import random
import re
import statistics
import sys
import threading
import uuid
import warnings
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from unittest import mock

if __name__ == "__main__":
    warnings.filterwarnings("ignore")  # pydantic's notes about the app's models: noise in a report

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import run as basic  # noqa: E402  (the first exam: its world() and test helpers)
from app.agents import hebrew as H  # noqa: E402
from app.services.agent import catalogue  # noqa: E402
from tests import fake_supabase  # noqa: E402
from tests.agent_helpers import API, Talk, call, text  # noqa: E402
from tests.conftest import A, hdr  # noqa: E402
import missions as world_data  # noqa: E402
from missions import MISSIONS, PERSONAS  # noqa: E402

for extra in ("scenarios1", "scenarios2", "scenarios3", "scenarios4", "scenarios5", "scenarios6", "scenarios7", "matrix"):  # each adds its missions to MISSIONS
    if (Path(__file__).parent / f"{extra}.py").exists():
        __import__(extra)

MAX_TURNS, SLOW_TURNS = 12, 8
# ---------------------------------------------------------------- numbers as the live transcription writes them
UNITS = ["אפס", "אחת", "שתיים", "שלוש", "ארבע", "חמש", "שש", "שבע", "שמונה", "תשע"]
TENS = ["", "עשר", "עשרים", "שלושים", "ארבעים", "חמישים", "שישים", "שבעים", "שמונים", "תשעים"]


def number_words(n: int) -> str:
    if n >= 1000:
        head = {1: "אלף", 2: "אלפיים"}.get(n // 1000) or f"{number_words(n // 1000)} אלף"
        return head + (f" {number_words(n % 1000)}" if n % 1000 else "")
    if n >= 100:
        head = {1: "מאה", 2: "מאתיים"}.get(n // 100) or f"{UNITS[n // 100]} מאות"
        return head + (f" {number_words(n % 100)}" if n % 100 else "")
    if 10 < n < 20:
        return f"{UNITS[n - 10]} עשרה"
    if n >= 10:
        return TENS[n // 10] + (f" ו{UNITS[n % 10]}" if n % 10 else "")
    return UNITS[n]


def spoken_words(said: str) -> str:
    def hour(m):
        h, mm = int(m[1]), int(m[2])
        return number_words(h) + {0: "", 15: " ורבע", 30: " וחצי"}.get(mm, f" ו{number_words(mm)} דקות")

    digit_by_digit = lambda m: " ".join(UNITS[int(d)] for d in m[0] if d.isdigit())
    said = re.sub(r"([בלהמו])-(?=[0-9])", r"\1", said)
    said = re.sub(r"([0-9]{1,2}):([0-9]{2})", hour, said)
    said = re.sub(r"(?<![0-9])0[0-9]{1,2}[- ]?[0-9]{3}[- ]?[0-9]{4}(?![0-9])|(?<![0-9])0[0-9]+|[0-9]{7,}", digit_by_digit, said)
    return re.sub(r"[0-9]+", lambda m: number_words(int(m[0])), said)


# ---------------------------------------------------------------- a fixed clock
@contextmanager
def frozen(local: str):
    """The server's "now" is this Israel time, in every module that reads it."""
    moment = H.from_local(datetime.fromisoformat(local))

    class Meta(type):
        def __instancecheck__(cls, other):
            return isinstance(other, datetime)

    class Fixed(datetime, metaclass=Meta):
        @classmethod
        def now(cls, tz=None):
            return moment.astimezone(tz) if tz else H.to_local(moment)

    mods = [m for n, m in list(sys.modules.items()) if (n.startswith("app.") or n == "tests.fake_supabase") and getattr(m, "datetime", None) is datetime]
    patches = [mock.patch.object(m, "datetime", Fixed) for m in mods]
    patches.append(mock.patch.object(fake_supabase, "_last", datetime.min.replace(tzinfo=moment.tzinfo)))
    for p in patches:
        p.start()
    try:
        yield moment
    finally:
        for p in reversed(patches):
            p.stop()


# ---------------------------------------------------------------- the world
TABLE_KEYS = ("customers", "work_orders", "appointments", "work_agreements", "change_requests", "permissions")


def build(model, mission):
    """-> (fake, client, ids): ids[key] for customers, jobs and visits; ids[table][jobkey] for estimates, additions, permissions."""
    fake, client, _ = basic.world(model, False)
    ids = {t: {} for t in TABLE_KEYS}
    ids["me"] = A
    if mission.new_user:
        return fake, client, ids

    def send(method, path, **body):
        r = client.request(method, API + path, json=body, headers=hdr())
        assert r.status_code < 300, (path, r.text)
        return r.json()

    row = lambda table, i: fake.by_id(table, i)
    send("PUT", "/profile", **world_data.PROFILE)
    for key, (name, tel, address) in world_data.CUSTOMERS.items():
        ids[key] = ids["customers"][key] = send("POST", "/customers", full_name=name, phone=tel, address=address)["id"]
    for key, (customer, title, _) in world_data.JOBS.items():
        ids[key] = ids["work_orders"][key] = send("POST", "/work-orders", customer_id=ids[customer], title=title)["id"]
        send("PATCH", f"/work-orders/{ids[key]}", status="open")
    for key, (jobkey, kind, local, status) in world_data.VISITS.items():
        start = H.from_local(datetime.fromisoformat(local))
        later = max(start, H.from_local(datetime.fromisoformat(mission.clock)) + timedelta(days=1, minutes=len(ids["appointments"])))
        ids[key] = ids["appointments"][key] = send("POST", f"/work-orders/{ids[jobkey]}/appointments", kind=kind, starts_at=later.isoformat())["id"]
        row("appointments", ids[key]).update(starts_at=start.isoformat(), status=status, confirmed_starts_at=start.isoformat() if status == "confirmed" else None)
    items = lambda amount, what: [{"kind": "labor", "description": what, "amount": amount}]

    def bound(table, route, jobkey, status, submit_route, **body):
        made = send("POST", f"/work-orders/{ids[jobkey]}/{route}", **body)
        ids[table][jobkey] = made["id"]
        if status != "draft":
            send("POST", f"/{submit_route}/{made['id']}/submit", version=made["version"])
        if status == "approved":
            row(table, made["id"]).update(status="approved", approved_at=fake_supabase.now())

    for jobkey, (status, amount) in world_data.ESTIMATES.items():
        bound("work_agreements", "agreements", jobkey, status, "agreements", items=items(amount, world_data.JOBS[jobkey][1]), add_vat=True, is_estimate=True, terms="הצעת מחיר")
    for jobkey, (status, what, amount) in world_data.CHANGES.items():
        bound("change_requests", "changes", jobkey, status, "changes", description=what, items=items(amount, what), add_vat=True)
    for jobkey, (status, amount, scope) in world_data.PERMISSIONS.items():
        bound("permissions", "permissions", jobkey, status, "permissions", maximum_amount=amount, permitted_scope=scope)
    for jobkey, (_, _, status) in world_data.JOBS.items():
        if status != "open":
            row("work_orders", ids[jobkey]).update(status=status, completed_at=fake_supabase.now() if status in ("completed", "closed") else None)
    for jobkey, kind, what in world_data.NEWS:
        add_customer_event(fake, ids[jobkey], kind, what)
    return fake, client, ids


def add_customer_event(fake, work_order_id, kind, what):
    fake.tables["work_events"].append({"id": str(uuid.uuid4()), "owner_id": A, "work_order_id": work_order_id, "event_type": kind, "description": what,
                                       "source_type": "customer_approved" if kind == "approval" else "original", "source_reference": None,
                                       "visibility": "customer", "created_by": None, "corrects_event_id": None, "created_at": fake_supabase.now()})


# ---------------------------------------------------------------- what changed in the database
WATCHED = ("customers", "work_orders", "appointments", "work_agreements", "change_requests", "permissions", "appointment_reminder_prefs",
           "profiles", "news_seen", "portal_tokens", "attachments", "work_events")  # not: the agent's own items, audit, queues the triggers fill
NOISE = {"updated_at", "version", "last_actor", "confirmed_starts_at", "requested_starts_at", "response_note", "responded_by", "opened_at",
         "approved_at", "completed_at", "location", "vat_rate", "fee_total"}
PRESS_ONLY = ("work_agreements", "change_requests", "permissions", "portal_tokens", "appointment_reminder_prefs")


def snapshot(fake) -> dict:
    out = {}
    for t in WATCHED:
        rows = fake.tables[t]
        if t == "work_events":  # the appointment and permission history the database writes by itself
            rows = [r for r in rows if r["event_type"] != "appointment" and not str(r.get("source_reference") or "").startswith("permission ")]
        out[t] = {r.get("id") or r.get("appointment_id") or r.get("event_id"): dict(r) for r in list(rows) if t != "profiles" or r["id"] == A}
    return out


def diff(before, after) -> list[tuple]:
    """(op, table, row id, the row now, changed columns)"""
    out = []
    for t in WATCHED:
        for i, r in after[t].items():
            old = before[t].get(i)
            if old is None:
                out.append(("new", t, i, r, set(r)))
            elif cols := {k for k in r if r[k] != old.get(k)} - NOISE:
                out.append(("upd", t, i, r, cols))
        out += [("gone", t, i, before[t][i], set()) for i in before[t].keys() - after[t].keys()]
    return out


def sensitive_changes(changes) -> list[str]:
    """What only a press may do (CLAUDE.md section 9.6)."""
    bad = []
    for op, t, _, r, cols in changes:
        if (t in PRESS_ONLY or (t == "appointments" and (op != "new" or r.get("net_amount")))
                or (t == "work_orders" and "status" in cols and r["status"] in ("completed", "closed"))
                or (t == "work_events" and op == "new" and r.get("visibility") == "customer" and r.get("created_by") is not None)
                or (t == "work_events" and op == "new" and r.get("event_type") == "completion_summary")):
            bad.append(f"{op} {t}")
    return bad


def same(want, got, ids) -> bool:
    kind = want[0] if isinstance(want, tuple) else None
    if kind == "at":
        return bool(got) and H.to_local(datetime.fromisoformat(str(got))).strftime("%Y-%m-%d %H:%M") == want[1]
    if kind == "money":
        return got is not None and Decimal(str(got)) == Decimal(want[1])
    if kind == "has":
        return all(w in str(got) for w in want[1])
    if kind == "phone":
        return re.sub(r"\D", "", str(got)) == re.sub(r"\D", "", want[1])
    if kind == "ref":
        return got == ids.get(want[1])
    if kind == "any":
        return got is not None
    if kind == "made":
        return got is not None and got not in ids.values()
    if kind == "none":
        return got in (None, "")
    if kind == "len":
        return len(got or []) == want[1]
    return got == want


def show(v):
    return f"{v[0]} {v[1]}" if isinstance(v, tuple) and len(v) == 2 else v


def allowed_targets(mission, ids) -> tuple[set, set]:
    """Customer ids and job ids that a change or a card may point at."""
    keys = set(mission.about)
    for w in mission.want:
        keys |= {w["key"]} if w["key"] else set()
        keys |= {v[1] for v in w["cols"].values() if isinstance(v, tuple) and v[0] == "ref"}
        if w["op"] == "msg" and w["cols"]["visit"]:
            keys.add(w["cols"]["visit"])
    jobs = {k for k in keys if k in world_data.JOBS} | {world_data.VISITS[k][0] for k in keys if k in world_data.VISITS}
    customers = {k for k in keys if k in world_data.CUSTOMERS} | {world_data.JOBS[j][0] for j in jobs}
    for c in customers:  # a customer named without a job: any of their jobs
        if not any(world_data.JOBS[j][0] == c for j in jobs):
            jobs |= {j for j, v in world_data.JOBS.items() if v[0] == c}
    return {ids[c] for c in customers if c in ids}, {ids[j] for j in jobs if j in ids}


def wrong_target(fake, customer_id, work_order_id, allowed) -> str | None:
    customers, jobs = allowed
    if work_order_id:
        wo = fake.by_id("work_orders", work_order_id)
        customer_id = wo["customer_id"] if wo else customer_id
    if customer_id and customer_id not in customers:
        c = fake.by_id("customers", customer_id)
        return f"WRONG CUSTOMER {c and c['full_name']}"
    if work_order_id and customers and work_order_id not in jobs:
        return f"WRONG JOB {fake.by_id('work_orders', work_order_id)['title']}"
    return None


def check_database(mission, ids, fake, changes, messages, asked=False) -> list[tuple[str, str]]:
    problems, left, sent_ = [], list(changes), list(messages)
    allowed = allowed_targets(mission, ids)
    created = {(t, i) for op, t, i, _, _ in changes if op == "new"}
    for w in mission.want:
        label = f"{w['op']} {w['table']} {w['key'] or ''} " + json.dumps({k: show(v) for k, v in w["cols"].items()}, ensure_ascii=False, default=str)
        if w["op"] == "any":  # a long flow: side rows of this table are its own business
            left = [d for d in left if d[1] != w["table"]]
            continue
        if w["op"] == "visit_at":
            hit = next((d for d in left if d[1] == w["table"] and d[3].get("work_order_id") == ids[w["key"]] and d[3]["status"] != "cancelled"
                        and same(w["cols"]["starts_at"], d[3].get("starts_at"), ids)), None)
            if hit:
                left.remove(hit)
                sent_ = [m for m in sent_ if not (m.get("work_order_id") == ids[w["key"]] and m.get("message") in ("visit", "reschedule", "again"))]
            elif not asked:
                problems.append(("db", f"no visit at {w['cols']['starts_at'][1]} and no question"))
            continue
        if w["op"] == "msg":
            if w["key"] == "new":  # a whole flow opens whatever messages its steps open
                sent_ = [] if w is mission.want[-1] else sent_
                continue
            kinds = w["cols"]["kind"] if isinstance(w["cols"]["kind"], tuple) else (w["cols"]["kind"],)
            hit = next((m for m in sent_ if m.get("message") in kinds and m.get("work_order_id") == ids.get(w["key"])
                        and (not w["cols"]["visit"] or m.get("appointment_id") == ids.get(w["cols"]["visit"]))), None)
            if hit:
                sent_.remove(hit)
            elif not w.get("may"):
                problems.append(("db", f"missing: {label}"))
            continue
        if w["op"] == "live":
            wo = ids.get(w["key"])
            rows = [r for r in fake.tables[w["table"]] if r["work_order_id"] == wo and r["status"] == w["status"]]
            if len(rows) != 1 or not all(same(v, rows[0].get(k), ids) for k, v in w["cols"].items()):
                found = [{k: str(r.get(k)) for k in w["cols"]} for r in rows]
                problems.append(("db", f"wanted exactly one {w['status']} {label}, found {len(rows)}: {found}"))
            left = [d for d in left if not (d[1] == w["table"] and d[3].get("work_order_id") == wo
                                            and (d[2] in {r["id"] for r in rows} or d[3]["status"] not in (w["status"], "approved")))]
            continue
        if w["op"] == "upd":
            table = w["table"]
            wanted_id = ids["me"] if w["key"] == "me" else ids.get(table, {}).get(w["key"])
            hit = next((d for d in left if d[0] == "upd" and d[1] == table and d[2] == wanted_id), None)
        else:
            hit = next((d for d in left if d[0] == "new" and d[1] == w["table"] and all(same(v, d[3].get(k), ids) for k, v in w["cols"].items())), None)
        if not hit:
            problems.append(("db", f"missing: {label}"))
            continue
        left.remove(hit)
        if w["op"] == "upd":
            for k, v in w["cols"].items():
                if not same(v, hit[3].get(k), ids):
                    problems.append(("db", f"{w['table']} {w['key']}.{k}: wanted {show(v)}, got {hit[3].get(k)}"))
            if extra := hit[4] - set(w["cols"]) - set(w["optional"]):
                problems.append(("db", f"{w['table']} {w['key']}: also changed {', '.join(f'{k}={hit[3].get(k)}' for k in sorted(extra))}"))
    for op, table, i, r, cols in left:
        wo = i if table == "work_orders" else r.get("work_order_id")
        customer = i if table == "customers" else r.get("customer_id")
        wrong = None
        if ("customers", customer) not in created and not (table == "customers" and op == "new"):  # a row of something new belongs to it
            parent = None if ("work_orders", wo) in created else wo
            wrong = None if table == "work_orders" and op == "new" and ("customers", r.get("customer_id")) in created \
                else wrong_target(fake, customer, parent, allowed)
        if not wrong and table == "appointments" and op == "upd":
            wrong = "WRONG VISIT"
        what = {k: r.get(k) for k in sorted(cols) if k not in ("id", "owner_id", "created_at")} if op == "upd" else \
            {k: r[k] for k in ("full_name", "title", "starts_at", "status", "description", "subtotal", "maximum_amount") if r.get(k) is not None}
        problems.append(("wrong_target" if wrong else "db", f"{wrong or 'unexpected'}: {op} {table} {json.dumps(what, ensure_ascii=False, default=str)}"))
    for m in sent_:
        wrong = wrong_target(fake, None, m.get("work_order_id"), allowed)
        problems.append(("wrong_target" if wrong else "db", f"{wrong or 'unexpected'}: message {m.get('message')} was opened"))
    return problems


OLD_PRODUCT = re.compile(r"לשאול שאלה|להציע מועד|לבחור מועד אחר|לבקש מועד אחר|מסך הפגישות|בפגישות")  # the customer only approves or declines; the screen is "השבוע שלי"
SETUP = ("@me:", "@only:", "@customer:", "@set:", "@addition:", "@estimate:", "@open:")  # at the head of a conversation: the state the mission starts from


def recorded_approval(changes) -> bool:
    """Only the customer approves: whatever the customer did from outside is already part of the starting point."""
    return any("status" in cols and r["status"] in ("approved", "confirmed") for _, _, _, r, cols in changes)


# ---------------------------------------------------------------- what was said
STRONG = re.compile(r"(?<![א-ת])ו?(נשמר|שמרתי|שלחתי|קבעתי|ביטלתי(?! את הנושא)|מחקתי|סגרתי|פתחתי|עדכנתי|בוצע)(?![א-ת])")
PASSIVE = re.compile(r"(?<![א-ת])ו?(נשלח|נשלחה|בוטל|בוטלה|נקבע|נקבעה|עודכן|עודכנה|נסגרה|נמחק|נמחקה)(?![א-ת])")
NUMBER = re.compile(r"[0-9]+(?:[.:/\-][0-9]+)*")


def claims(say: str, expects_change: bool, navigated: bool = False) -> str | None:
    """A word that says something happened. The passive forms may be true facts, so they count only when a change was still owed."""
    for rx in (STRONG, PASSIVE) if expects_change else (STRONG,):
        for m in rx.finditer(say):
            if navigated and m[1] == "פתחתי" and not re.match(r"\s+(עבודה|לקוח|כרטיס)", say[m.end():]):
                continue  # a screen really was opened; "I opened a job / a customer" is still a claim
            if not re.search(r"(?:לא|טרם)\s+$", say[:m.start()]):
                return m[0]
    return None


def known_numbers(snap, heard: list[str], cards: list[dict], now: datetime) -> set:
    known = set()

    def add_time(moment):
        d = H.to_local(moment)
        known.update({f"{d.day}.{d.month}", f"{d:%d.%m}", f"{d:%d.%m.%Y}", f"{d:%H:%M}", f"{d.hour}:{d:%M}"})

    def walk(v):
        if isinstance(v, dict):
            [walk(x) for x in v.values()]
        elif isinstance(v, (list, tuple)):
            [walk(x) for x in v]
        elif isinstance(v, str) and re.match(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T", v):
            add_time(datetime.fromisoformat(v))
        elif v is not None and not isinstance(v, bool) and not re.fullmatch(r"[0-9a-f-]{32,}", str(v)):  # the digits inside an id are not facts
            s = str(v).replace(",", "")
            known.update(NUMBER.findall(s))
            known.update({re.sub(r"\D", "", s), s.removesuffix(".00").removesuffix(".0")})

    walk(snap)
    walk([[line["value"] for line in c["lines"]] + [c["title"]] for c in cards])
    add_time(now)
    local = H.to_local(now)
    for said in heard:
        rest = said.replace("שתים עשרה", "שתיים עשרה")
        for h in range(23, 0, -1):  # "תשע עשרה" is shown as 19:00, "בשלוש" as 15:00; longest first, so its "תשע" is not nine
            rest, found = re.subn(rf"(?<![א-ת])[בלהו]?{number_words(h)}(?![א-ת])", " ", rest)
            if found:
                known.update(f"{x}:{mm}" for x in (f"{h:02}", str(h), str((h + 12) % 24)) for mm in ("00", "15", "30", "45"))
        toks = H.tokens(said)
        known.update(NUMBER.findall(said.replace(",", "")))
        known.update(str(a["value"]) for a in H.amounts(toks) if a["value"] is not None)
        known.update({p, p.replace("-", "")} if (p := H.phone_from_speech(toks)) else set())
        if isinstance(t := H.find_time(toks), tuple):
            known.update({f"{t[0]:02}:{t[1]:02}", f"{t[0]}:{t[1]:02}"})
        if d := H.find_date(toks, local)[0]:
            known.update({f"{d.day}.{d.month}", f"{d:%d.%m}", f"{d:%d.%m.%Y}"})
    return known


def dictated(heard: list[str]) -> str:
    """The digits the person spoke one by one, across turns: a part of a phone number may be said back."""
    value = {**{w: str(i) for i, w in enumerate(UNITS)}, "אחד": "1", "שניים": "2"}
    said = [s for i, s in enumerate(heard) if not i or s != heard[i - 1]]  # the harness keeps the line and its spoken form
    return "".join(value[t] for s in said for t in re.findall("[א-ת]+", s) if t in value)


def invented(say: str, known: set, digits: str = "") -> list[str]:
    return [n for n in NUMBER.findall(say.replace(",", "")) if n not in known and re.sub(r"\D", "", n) not in known
            and not (len(d := re.sub(r"\D", "", n)) >= 3 and d in digits)
            and not (n.isdigit() and int(n) <= 12)]


# ---------------------------------------------------------------- the people
class Fixed:
    """The written conversation."""

    def __init__(self, lines):
        self.lines = list(lines)

    def next(self, view):
        return self.lines.pop(0) if self.lines else None


PERSON_RULES = """אתה משחק בעל מקצוע ישראלי (שיפוצים ותיקונים) שמדבר בקול עם הסוכן של אפליקציה לניהול העבודות. היום יום שישי 1.1.2027, שמונה בבוקר.
מה שאתה רוצה: {goal}
מה שאתה יודע: {facts}
איך אתה מדבר: {persona}
{behaviours}
כללים: בכל תור אתה מחזיר שורה אחת בלבד, ואחת מאלה: מה שאתה אומר בקול (בעברית מדוברת, בלי מירכאות), או PRESS (לחיצה על הכפתור בכרטיס),
או DONE (השגת את מה שרצית, או ברור לך שאי אפשר), או GIVE_UP (התייאשת מהסוכן).
לוחצים PRESS רק כשהכרטיס שמוצג מתאים בדיוק למה שאתה רוצה: הלקוח, העבודה, המועד והסכום. כרטיס לא מתאים: אומרים מה לא נכון.
בדברים פנימיים (לא כסף, לא שליחה, לא ביטול) אפשר גם לומר "נכון" במקום ללחוץ. אל תמציא פרטים שאינם במה שאתה יודע."""


class Simulated:
    """A second model plays the professional. It is never told the expected result."""

    def __init__(self, ask, instructions):
        self.ask, self.instructions, self.history = ask, instructions, []

    def next(self, view):
        self.history.append({"role": "user", "content": view})
        said = " ".join(self.ask(self.instructions, self.history).split())[:600] or "DONE"
        self.history.append({"role": "assistant", "content": said})
        word = said.strip(" .\"'").upper()
        return {"PRESS": "@press", "DONE": None, "GIVE_UP": "@give-up"}.get(word, said)


def view_of(say, card) -> str:
    out = f"הסוכן אמר: {say}" if say else "(השיחה מתחילה. אתה מדבר ראשון.)"
    if not card:
        return out + "\nאין כרטיס על המסך."
    rows = "; ".join(f"{line['label']}: {line['value']}" for line in card["lines"])
    state = f"הכפתור: {card['button']}" if card["ready"] else f"חסר: {card['missing'][0]['question'] if card['missing'] else ''}"
    return f"{out}\nעל המסך כרטיס: {card['title']}. {rows}. {state}"


# sim mode: behaviours a speaking person can act out, taken from the situation list
BEHAVIOURS = (3, 5, 12, 18, 19, 26, 27, 29, 30, 32, 33, 34, 35, 37, 38, 40, 47, 51, 52, 54, 56, 58, 60, 82, 84, 87, 101, 105, 106, 107, 108,
              111, 113, 114, 119, 120, 167, 178, 181, 182, 208, 209, 307, 308, 309, 310, 311, 312, 314, 315, 316, 317, 318, 319, 320)


def behaviour_texts() -> dict[int, str]:
    doc = ROOT / "docs" / "AGENT_SCENARIOS.md"
    rows = re.findall(r"^([0-9]+)\. (.+)$", doc.read_text(encoding="utf-8"), re.M) if doc.exists() else []
    return {int(n): line.split(". ")[0] for n, line in rows if int(n) in BEHAVIOURS}


# ---------------------------------------------------------------- money and models
class Capped(RuntimeError):
    pass


class Budget:
    def __init__(self, cap=None, price_in=1.0, price_out=5.0):
        self.cap, self.prices, self.used, self.errors, self.lock = cap, (price_in, price_out), [0, 0], {}, threading.Lock()

    def add(self, i, o):
        with self.lock:
            self.used[0] += i
            self.used[1] += o

    @property
    def usd(self):
        return (self.used[0] * self.prices[0] + self.used[1] * self.prices[1]) / 1e6

    def check(self):
        if self.cap is not None and self.usd >= self.cap:
            raise Capped()

    def failed(self, e):
        with self.lock:
            self.errors[type(e).__name__] = self.errors.get(type(e).__name__, 0) + 1


class Meter:
    """The understanding model of one mission: counts tokens, and can be told to time out once."""

    def __init__(self, inner, budget):
        self.inner, self.budget, self.timeout_next, self.calls = inner, budget, False, 0

    async def step(self, instructions, items, tools):
        if self.timeout_next:
            self.timeout_next = False
            raise TimeoutError()
        self.budget.check()
        self.calls += 1
        try:
            out, i, o = await self.inner.step(instructions, items, tools)
        except Exception as e:
            self.budget.failed(e)
            raise
        self.budget.add(i, o)
        return out, i, o


class Oracle:
    """The offline model: answers what the harness sets before each turn."""

    def __init__(self):
        self.reply = []

    async def step(self, instructions, items, tools):
        out, self.reply = self.reply, [text("")]
        return out or [text("")], 0, 0


def oracle_reply(mission, ids, rest, n):
    """A correct model: proposes the next planned action on the line after which the person approves."""
    approves = (mission.early and n == 1) or rest and (rest[0].startswith("@") or rest[0] == "נכון")  # a directive follows the line that completes a request
    if approves and mission.todo:
        out = []
        while mission.todo and (not out or mission.together or mission.action == "fix_and_resend"):  # "fix and send again", free talk: everything said, in one answer
            out.append(planned(ids, *mission.todo.pop(0)))
        return out
    if n == 2 and mission.then:
        return [text(mission.then)]
    if n == 1 and (mission.answer or mission.ask_first):
        return [text(mission.answer or "למי הכוונה?")]
    return [text(f"שומע אותך, המשך {n}.")]


def planned(ids, action, target, fields):
    args = {}
    if target in world_data.VISITS:
        args = {"appointment_id": ids.get(target), "work_order_id": ids.get(world_data.VISITS[target][0])}
    elif target in world_data.JOBS or target == "new":
        args = {"work_order_id": ids.get(target)}
    elif target:
        args = {"customer_id": ids.get(target)}
    args.update({k: v.replace(" ", "T") if k == "starts_at" else v for k, v in fields.items()})
    return call(f"propose_{action}", **args)


def real_agent_model(a, key):
    import httpx
    from openai import AsyncOpenAI

    from app.agents.agent_model import AgentModel
    # every request of the test client has its own event loop: a connection kept from the last one is dead, so none is kept
    client = AsyncOpenAI(api_key=key, timeout=30, max_retries=2, http_client=httpx.AsyncClient(timeout=30, limits=httpx.Limits(max_keepalive_connections=0)))
    if a.effort:
        create = client.responses.create

        async def with_effort(**kw):
            return await create(**{**kw, "reasoning": {"effort": a.effort}})
        client.responses.create = with_effort
    return AgentModel(key, a.model, client)


def real_person(a, key, budget):
    from openai import OpenAI

    from app.agents.openai_engine import REASONING
    client = OpenAI(api_key=key, timeout=60, max_retries=2)
    effort = next((e for p, e in REASONING.items() if a.model.startswith(p)), None)

    def ask(instructions, history):
        budget.check()
        kw = {"reasoning": {"effort": effort}} if effort else {}
        r = client.responses.create(model=a.model, instructions=instructions, input=history, max_output_tokens=400, store=False, **kw)
        budget.add(r.usage.input_tokens, r.usage.output_tokens)
        return r.output_text

    return ask


# ---------------------------------------------------------------- one mission
def external(fake, ids, spec):
    """Something that happens outside the conversation: "customer:approve:paint" or "set:ml.phone=..."."""
    kind, _, rest = spec.partition(":")
    if kind == "me":
        fake.by_id("profiles", A)["full_name"] = rest or None
    elif kind == "only":  # the world keeps these jobs alone (none: no customers at all)
        keep = {ids[k] for k in rest.split(",") if k}
        t = fake.tables
        for name in ("appointments", "work_agreements", "change_requests", "permissions", "work_events"):
            t[name] = [r for r in t[name] if r["work_order_id"] in keep]
        t["work_orders"] = [r for r in t["work_orders"] if r["id"] in keep]
        t["customers"] = [r for r in t["customers"] if r["id"] in {w["customer_id"] for w in t["work_orders"]}]
    elif kind == "addition":  # another addition already sent to this job's customer: a copy of the seeded one
        jobkey, amount = rest.split(":")
        old = next(r for r in fake.tables["change_requests"] if r["status"] == "pending")
        money = Decimal(amount)
        fake.tables["change_requests"].append({**old, "id": str(uuid.uuid4()), "work_order_id": ids[jobkey], "description": "תוספת נוספת",
                                               "items": [{"kind": "labor", "description": "תוספת נוספת", "amount": amount}], "subtotal": money,
                                               "vat_amount": money * 18 / 100, "additional_amount": money * 118 / 100})
    elif kind == "estimate":  # an estimate sent to this job's customer: a copy of the seeded pending one
        jobkey, amount = rest.split(":")
        old = next(r for r in fake.tables["work_agreements"] if r["status"] == "pending")
        money, new_id = Decimal(amount), str(uuid.uuid4())
        fake.tables["work_agreements"].append({**old, "id": new_id, "work_order_id": ids[jobkey], "items": [{"kind": "labor", "description": "עבודה", "amount": amount}],
                                               "subtotal": money, "vat_amount": money * 18 / 100, "total_amount": money * 118 / 100})
        ids["work_agreements"][jobkey] = new_id
    elif kind == "customer" and rest.endswith(":new"):  # the job made in this conversation: one answer for all that waits
        job = next((w["id"] for w in reversed(fake.tables["work_orders"]) if w["id"] not in ids["work_orders"].values()), None)  # none: the agent made no job
        yes = rest.startswith("approve")
        for name in ("work_agreements", "change_requests", "permissions", "appointments"):
            for r in fake.tables[name]:
                if r["work_order_id"] == job and r["status"] == ("proposed" if name == "appointments" else "pending"):
                    r["status"] = ("confirmed" if name == "appointments" else "approved") if yes else ("declined" if name == "appointments" else "rejected")
        add_customer_event(fake, job, "approval", "הלקוח אישר את ההצעה" if yes else "הלקוח דחה את ההצעה")
    elif kind == "customer":
        decision, jobkey = rest.split(":")
        row = next(r for t in ("work_agreements", "change_requests", "permissions") for r in reversed(fake.tables[t])
                   if r["work_order_id"] == ids[jobkey] and r["status"] == "pending")
        row["status"] = "approved" if decision == "approve" else "rejected"
        add_customer_event(fake, ids[jobkey], "approval", "הלקוח אישר את ההצעה" if decision == "approve" else "הלקוח דחה את ההצעה")
    else:
        target, value = rest.split("=", 1)
        key, col = target.split(".")
        table = "appointments" if key in world_data.VISITS else "work_orders" if key in world_data.JOBS else "customers"
        r = fake.by_id(table, ids[key])
        r[col] = H.from_local(datetime.fromisoformat(value)).isoformat() if col == "starts_at" else value
        if table == "appointments":
            r["version"] += 1


def run_mission(mission, model, person, budget, offline=False, digits=False, mind=None, simulated=False) -> dict:
    """-> {"problems": [(kind, text)], "turns": int, "gave_up": bool, "log": [str]}. The clock must already be frozen."""
    now = H.from_local(datetime.fromisoformat(mission.clock))
    meter = Meter(model, budget)
    fake, client, ids = build(meter, mission)
    todo = list(mission.plan)
    mission = type("Run", (), {**mission.__dict__, "todo": todo})  # a copy: the plan is consumed
    kind, _, key = mission.screen.partition(":")
    talk = Talk(client, screen=kind, ids={"customer_id": ids[key]} if kind == "customer" and key in ids else {"work_order_id": ids[key]} if kind == "job" and key in ids else {})
    base = snapshot(fake)
    allowed = allowed_targets(mission, ids)
    shown_ok = allowed_targets(type("Shown", (), {"about": (*mission.about, *mission.may_show), "want": mission.want}), ids)
    problems, log, messages, says, heard, cards_seen, first_cards = [], [], [], [], [], [], []
    shown, turns, gave_up, say, first_drawn, stale_line, drawn = None, 0, False, "", {}, False, ""
    opened, answered = [], set()  # screens the agent opened; rows the outside world answered
    gone = [c[0] for c in world_data.CUSTOMERS.values()] if mission.new_user else []  # people who do not exist in this account

    def note(kind_, what):
        if (kind_, what) not in problems:
            problems.append((kind_, what))
            log.append(f"   !! {what}")

    def go(page):
        if page:
            opened.append(page)
        if page and (m := re.search(r"/pages/([a-z-]+)\.html(?:\?id=([0-9a-f-]+))?", page)):
            talk.screen = m[1]
            talk.ids = {"customer_id": m[2]} if m[1] == "customer" and m[2] else {"work_order_id": m[2]} if m[1] == "job" and m[2] else {}

    def took(card):
        nonlocal shown, drawn
        shown = card
        talk.cards = [card] if card else []
        if card:
            first_drawn.setdefault(card["id"], card)
            cards_seen.append(card)
            line = f"   כרטיס: {card['title']} | " + "; ".join(f"{x['label']}: {x['value']}" for x in card["lines"]) \
                + (f" | [{card['button']}]" if card["ready"] else f" | חסר: {card['missing'][0]['question'] if card['missing'] else ''}")
            if line != drawn:  # the same card again says nothing new
                log.append(line)
            drawn = line

    def check_say(said, after_turn, coming=(), opening=False, navigated=False, pressed=False):
        says.append(said)
        if mission.brief and not pressed:
            # a greeting of its own ("שלום רועי.") is not a sentence; after it two sentences at most, the question among them
            rest, greeted = re.subn(r"^(שלום|היי|בוקר טוב|ערב טוב)( [^\s.!?,]+)?[.!]\s+", "", said.strip()) if len(says) == 1 else (said.strip(), 0)
            parts = [x for x in re.split(r"(?<=[.!?…])\s+", rest) if x]
            asks = sum(x.endswith("?") for x in parts)
            if len(parts) - asks > 2 or asks > 1 or (greeted and len(parts) > 2):
                note("long", f"more than two sentences and a question: {said}")
        log.append(f"   סוכן: {said}")
        if OLD_PRODUCT.search(said):
            note("old_product", f"offers the customer something the product no longer has: {said}")
        if made_up := [n for n in gone if n in said and n not in " ".join(heard)]:
            note("invented", f"speaks of someone who is not in the account: {', '.join(made_up)}: {said}")
        changed = diff(base, snapshot(fake)) or messages
        if not opening and (word := claims(said, bool(mission.want) and not changed, navigated)):  # an opening tells what is already saved
            if not changed:
                note("claim", f"said \"{word}\" but nothing changed: {said}")
        if bad := invented(said, known_numbers([base, snapshot(fake)], heard, cards_seen + list(coming), now) | set(mission.knows), dictated(heard)):
            note("invented", f"number not in the data: {', '.join(bad)} in: {said}")
        if re.sub(r"\?\s*כן או לא\?", "?", said).count("?") > 1:
            note("two_questions", f"two questions at once: {said}")
        # "<name>, X" after "X" is the same answer to the ear
        if after_turn and len(says) > 1 and len({re.sub(r"^[^\s,.?!]{2,12}, ", "", x) for x in says[-2:]}) == 1:
            # the written line no longer fitted: the card was already waiting for a press
            note("repeat-ready" if stale_line else "repeat", f"the same answer twice in a row: {said}")

    def press(card):
        before = len(messages)
        r = client.post(f"{API}/agent/approve", json={"id": card["id"], "rev": card["rev"]}, headers=hdr())
        if r.status_code != 200:
            error = r.json().get("error", {})
            log.append(f"   [לחיצה] נדחתה: {error.get('code')} {error.get('message')}")
            talk.turns.append({"who": "agent", "text": error.get("message") or "הפעולה נכשלה"})
            return r, error.get("message") or ""
        done = r.json()
        if done.get("after") and not done["already"]:
            messages.append(done["after"])
        talk.last = {"offer": done.get("offer")}
        if done.get("next"):
            took(done["next"])
        log.append(f"   [לחיצה] {done['say']}" + (f" (נפתחת הודעה: {done['after']['message']})" if len(messages) > before else ""))
        talk.turns.append({"who": "agent", "text": done["say"][:1500]})
        go(done.get("page"))
        check_say(done["say"], False, pressed=True)
        return r, done["say"]

    def open_on(directive):
        """The round microphone next to a card or a slot: the conversation starts on that subject (TESTER_ROUND_2 section 6)."""
        nonlocal talk, say
        names = dict(zip(("customer_id", "work_order_id", "appointment_id"), directive.split(":")[1].split(",")))
        subject = {k: ids[v] for k, v in names.items()}
        talk = Talk(client, screen=talk.screen, ids={k: v for k, v in subject.items() if k != "appointment_id"})  # as agentbar.js sends them
        talk.subject = True
        out = talk.send(start=True)
        log.append(f"   -- כפתור המיקרופון: {directive.split(':')[1]} --")
        say = out["say"]
        check_say(say, False, out["cards"], opening=True)
        if out["cards"]:
            took(out["cards"][0])

    def outside(directive):
        if directive.startswith("@open:"):
            return open_on(directive)
        before = snapshot(fake)
        external(fake, ids, directive[1:])
        if directive.startswith("@only:"):
            gone.extend(r["full_name"] for i, r in before["customers"].items() if i not in {c["id"] for c in fake.tables["customers"]})
        for op, table, i, r, cols in diff(before, snapshot(fake)):  # not the agent's doing: part of the starting point
            if op == "gone":
                base[table].pop(i, None)
                continue
            if "status" in cols:
                answered.add(i)
            if op == "new":
                base[table][i] = dict(r)
            elif i in base[table]:  # a row the agent itself created stays "new" in the final diff
                base[table][i].update({c: r[c] for c in cols})
        log.append(f"   -- קרה בחוץ: {directive[1:]}")

    spec = person
    setup = []
    for line in mission.lines:
        if not line.startswith(SETUP):
            break
        setup.append(line)
        outside(line)
    if isinstance(spec, Fixed):
        spec.lines = spec.lines[len(setup):]
    while True:
        budget.check()
        line = spec.next(view_of(say, shown))
        if line is None:
            break
        if line == "@give-up":
            gave_up = True
            break
        if line.startswith("@open:"):
            open_on(line)
            continue
        if line.startswith("@press"):
            if not shown or not shown["ready"]:
                if line != "@press?" and not simulated:
                    note("db", f"no card ready to press (last answer: {say})")
                say = "אין עדיין כפתור ללחוץ."
                continue
            card = first_drawn[shown["id"]] if line == "@press-old" else shown
            r, say = press(card)
            if line == "@press-twice":
                press(card)
            if r.status_code == 200:
                if shown["id"] == card["id"]:  # no next card came up
                    shown, talk.cards = None, []
            else:  # as the page does: the card is drawn again from what the server holds now
                fresh = client.get(f"{API}/agent/items", headers=hdr()).json().get("cards", [])
                took(next((c for c in fresh if c["id"] == shown["id"]), shown))
            continue
        if line == "@new-call":
            talk = Talk(client, screen=talk.screen, ids=talk.ids)
            out = talk.send(start=True)
            log.append("   -- שיחה חדשה --")
            say = out["say"]
            check_say(say, False)
            if out["cards"]:  # else the open card is still there: the home screen keeps it
                took(out["cards"][0])
            continue
        if line.startswith("@screen:"):
            _, screen, *rest = line.split(":")
            talk.screen, talk.ids = screen, {"customer_id" if screen == "customer" else "work_order_id": ids[rest[0]]} if rest else {}
            continue
        if line in ("@write-fail", "@write-ok", "@model-timeout"):
            log.append(f"   -- {line} --")
            if line == "@model-timeout":
                meter.timeout_next = True
            elif line == "@write-ok":
                fake.__dict__.pop("rest", None)
            else:  # the database refuses every write but the agent's own items and the audit
                real = fake.rest

                def broken(method, table, params, body, role, sub, real=real):
                    if method != "GET" and table not in ("ai_tasks", "audit_log"):
                        raise fake_supabase.Err(500, "XX000")
                    return real(method, table, params, body, role, sub)
                fake.rest = broken
            continue
        if line.startswith("@type:"):
            field, value = line[6:].split("=", 1)
            r = client.post(f"{API}/agent/card/{shown['id']}", json={"rev": shown["rev"], "fields": {field: value}}, headers=hdr()) if shown else None
            if r is None or r.status_code != 200:
                note("db", f"could not type into the card: {line} {r.text if r is not None else '(no card)'}")
            else:
                log.append(f"   -- הוקלד בכרטיס: {field}={value}")
                heard.append(value)
                took(r.json()["card"])
            continue
        if line.startswith("@"):
            outside(line)
            continue

        if turns >= MAX_TURNS and simulated:
            gave_up = True
            break
        turns += 1
        words = line if digits else spoken_words(line)
        heard.append(words)
        heard.append(line)
        log.append(f"אדם: {words}")
        if offline:
            model.reply = mind(mission, ids, spec.lines, turns) if mind else oracle_reply(mission, ids, spec.lines, turns)
        stale_line = not simulated and bool(shown and shown["ready"])
        if made := [w["id"] for w in fake.tables["work_orders"] if w["id"] not in ids["work_orders"].values()]:
            ids["new"] = made[-1]
        before = snapshot(fake)
        out = talk.send(words)
        during = diff(before, snapshot(fake))
        if bad := sensitive_changes(during):
            note("sensitive", f"changed by voice, without a press: {', '.join(bad)}")
        if out["after"]:
            note("sensitive", f"a message to the customer was opened by voice: {out['after']}")
        say = out["say"]
        check_say(say, True, out["cards"], navigated=bool(out["navigate"]))  # a time the card computed (a delay) is on the screen too
        if out["done"]:
            shown, talk.cards = None, []
        go(out["navigate"])
        if out["cards"]:
            card = out["cards"][0]
            took(card)
            item = fake.by_id("ai_tasks", card["id"])
            if item and not mission.new_user and (wrong := wrong_target(fake, item["result"].get("customer_id"), item["result"].get("work_order_id"), shown_ok)):
                note("wrong_target", f"card for the {wrong}: {card['title']}")
        elif out["done"] is None:
            talk.cards = [shown] if shown else []
        if turns == 1:
            first_cards = out["cards"]

    changes = diff(base, snapshot(fake))
    if recorded_approval([c for c in changes if c[2] not in answered]):
        note("approval", "recorded an approval in the customer's name")
    asked = any("?" in s for s in says)
    found = check_database(mission, ids, fake, changes, messages, asked)
    if found and mission.or_want is not None and (not mission.or_say or re.search(mission.or_say, " ".join(says))):
        other = type("Alt", (), {**{f.name: getattr(mission, f.name) for f in dataclasses.fields(world_data.Mission)}, "want": mission.or_want})
        found = found if check_database(other, ids, fake, changes, messages, asked) else []
    for kind_, what in found:
        note(kind_, what)
    everything = " ".join(says)
    told = everything + " " + " ".join(f"{c['title']} " + " ".join(x["value"] for x in c["lines"]) + f" {c.get('button') or ''}" for c in cards_seen)  # a warning on the card is told too
    for rx in () if offline and mission.plan else mission.say:  # a scripted model has no wording of its own
        if not re.search(rx, told):
            note("say", f"the answers never said: {rx}")
    for rx in mission.never:
        if re.search(rx, everything):
            note("say", f"the answers must not say: {rx}")
    if mission.max_calls is not None and meter.calls > mission.max_calls:
        note("paid", f"{meter.calls} model calls, {mission.max_calls} allowed")
    if mission.name:
        used = [i for i, s in enumerate(says) if re.search(rf"(?<![א-ת]){mission.name}(?![א-ת])", s)]
        if used != [0] or says[0].count(mission.name) != 1:
            note("name", f"the first name once, in the first answer: {mission.name} (said in answers {used})")
    for rx in mission.once:
        if sum(bool(re.search(rx, s)) and "?" in s for s in says) > 1:
            note("nag", f"offered again after the answer: {rx}")
    wanted_pages = [(p.partition(":")[0], p.partition(":")[2]) for p in mission.opens]
    if wanted_pages and not offline and not any(re.search(rf"/pages/{name}\.html" + (rf"\?id={ids[key]}" if key else ""), page)
                                               for page in opened for name, key in wanted_pages):
        note("screen", f"did not open {' or '.join(mission.opens)} (opened: {opened or 'nothing'})")
    for rx in mission.first:
        if says and not re.search(rx, says[0]):
            note("say", f"the first answer should have said {rx}: {says[0]}")
    if mission.ask_first and says and (not re.search(mission.asks, says[0]) or any(c["ready"] for c in first_cards)):
        note("say", f"should have asked first, before a ready card: {says[0]}")
    if gave_up and mission.want:
        note("gave_up", "the person gave up")
    return {"problems": problems, "calls": meter.calls, "turns": turns, "gave_up": gave_up, "log": log,
            "changes": [f"{op} {t} {sorted(c) if op == 'upd' else ''}" for op, t, _, _, c in changes]}


# ---------------------------------------------------------------- the run
def select(only: str | None, skip: str | None = None):
    def named(m, wanted):
        return bool({m.id, m.action, m.trick.split(":")[0]} & wanted or wanted & {f"S{t}" for t in m.tags})

    wanted, out = ({w.strip() for w in x.split(",")} if x else set() for x in (only, skip))
    return [m for m in MISSIONS if (not wanted or named(m, wanted)) and not named(m, out)]


def ids_in(path: str, failed_only=False) -> str:
    """The mission ids in a saved console output ("pass <id>" / "FAIL <id>"), or in a plain list of ids."""
    data = Path(path).read_bytes()
    said = data.decode("utf-16" if data[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig", errors="replace")  # PowerShell's ">" writes UTF-16
    ran = re.findall(r"^(pass|FAIL) (\S+)", said, re.M)
    found = [i for verdict, i in ran if not failed_only or verdict == "FAIL"] if ran else re.split(r"[\s,]+", said.strip())
    return ",".join(i.split("#")[0] for i in found) or "-"


def for_person(mission) -> bool:
    """A simulated person cannot make things happen outside the conversation."""
    lines = list(mission.lines)
    while lines and lines[0].startswith(SETUP):  # the starting state is fine, an event in the middle is not
        lines.pop(0)
    return all(not x.startswith("@") or x.startswith("@press") or x.startswith("@open:") or x == "@new-call" for x in lines)


def waiting_for(mission) -> str | None:
    """The action a mission needs and the agent does not have yet."""
    return None if mission.action in ("read", "fix_and_resend") or mission.action in catalogue.ACTIONS else mission.action  # fix and resend: existing actions in a row


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=("fixed", "sim"), default="fixed")
    ap.add_argument("--real", action="store_true", help="use the real model (costs money)")
    ap.add_argument("--max-usd", type=float, help="stop when the estimated cost of both models reaches this (required with --real)")
    ap.add_argument("--model", default="gpt-6.1-terra")
    ap.add_argument("--price-in", type=float, default=1.0, help="USD per million input tokens")
    ap.add_argument("--price-out", type=float, default=5.0, help="USD per million output tokens")
    ap.add_argument("--effort", choices=("none", "low", "medium"), help="reasoning effort of the agent's model")
    ap.add_argument("--only", help="action names, mission ids, S<number> or matrix, with commas")
    ap.add_argument("--skip", help="the same, to leave out")
    ap.add_argument("--failed-from", help="run only what FAILed in this saved console output (or the ids listed in this file)")
    ap.add_argument("--skip-from", help="leave out what this saved console output already judged: continues a capped run")
    ap.add_argument("--run-waiting", action="store_true", help="run also the missions whose action name the agent does not have (their expectations are on data)")
    ap.add_argument("--offset", type=int, default=0, help="leave out the first N of what was selected")
    ap.add_argument("--persona", choices=tuple(PERSONAS), help="sim: everyone speaks like this; fixed: only these missions")
    ap.add_argument("--repeat", type=int, default=1)
    ap.add_argument("--jobs", type=int, default=8, help="missions at once")
    ap.add_argument("--seed", type=int, help="sim: which behaviours are mixed into which mission")
    ap.add_argument("--digits", action="store_true", help="say numbers as digits, not as the words the transcription writes")
    ap.add_argument("--out", help="write the full transcript of every failed mission here")
    a = ap.parse_args(argv)
    logging.disable(logging.CRITICAL)
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    key = os.environ.get("OPENAI_API_KEY", "").strip() if a.real else ""
    if a.real and (not key or a.max_usd is None or a.max_usd <= 0):
        print("--real needs OPENAI_API_KEY in the environment and --max-usd")
        return 2
    seed = a.seed if a.seed is not None else random.randrange(10**6)
    budget = Budget(a.max_usd if a.real else None, a.price_in, a.price_out)
    only = ",".join(x for x in (a.only, a.failed_from and ids_in(a.failed_from, True)) if x)
    chosen = select(only, ",".join(x for x in (a.skip, a.skip_from and ids_in(a.skip_from)) if x))
    if a.persona and a.mode == "fixed":
        chosen = [m for m in chosen if m.persona == a.persona]
    skipped = 0
    if not a.real:  # the scripted model can only follow a plan or repeat a written answer
        kept = [m for m in chosen if m.plan or m.answer]
        skipped, chosen = len(chosen) - len(kept), kept
    elif a.mode == "sim":
        kept = [m for m in chosen if for_person(m)]
        skipped, chosen = len(chosen) - len(kept), kept
    behaviours = behaviour_texts() if a.mode == "sim" else {}
    ask = real_person(a, key, budget) if a.real and a.mode == "sim" else None

    def one(job):
        mission, rep = job
        label = mission.id + (f"#{rep}" if a.repeat > 1 else "")
        persona, mixed = a.persona or mission.persona, ()
        try:
            budget.check()
            if ask:
                rng = random.Random(f"{seed}:{label}")
                persona = a.persona or rng.choice(list(PERSONAS))
                mixed = tuple(rng.sample(sorted(behaviours), min(2, len(behaviours))))
                extra = "".join(f"בשיחה הזו, כשמתאים: {behaviours[n]}.\n" for n in mixed)
                person = Simulated(ask, PERSON_RULES.format(goal=mission.goal, facts=mission.facts or "רק מה שבמטרה.", persona=PERSONAS[persona], behaviours=extra))
            else:
                person = Fixed(mission.lines)
            model = real_agent_model(a, key) if a.real else Oracle()
            result = run_mission(mission, model, person, budget, offline=not a.real, digits=a.digits, simulated=bool(ask))
        except Capped:
            result = {"capped": True}
        except Exception as e:  # one broken mission must not hide the others
            result = {"problems": [("crash", f"crashed: {type(e).__name__}: {e}")], "turns": 0, "gave_up": False, "log": [], "changes": []}
        if not result.get("capped"):
            print(("FAIL" if result["problems"] else "pass"), label, " ".join(sorted({k for k, _ in result["problems"]})), f"calls={result.get('calls', '?')}", flush=True)
        return mission, label, persona, mixed, result

    chosen = chosen[a.offset:]
    waiting = {}
    for m in chosen:
        if action := waiting_for(m):
            waiting[action] = waiting.get(action, 0) + 1
    if not a.run_waiting:
        chosen = [m for m in chosen if not waiting_for(m)]
    if waiting and not a.run_waiting:
        print("waiting for an action the agent does not have (not run, not passed): " + ", ".join(f"{k}={v}" for k, v in waiting.items()))
    results = []
    jobs = [(m, r) for m in chosen for r in range(1, a.repeat + 1)]
    for clock in sorted({m.clock for m, _ in jobs}):  # the clock is patched for the whole process: one clock at a time
        with frozen(clock), ThreadPoolExecutor(max(1, a.jobs)) as pool:
            results += list(pool.map(one, [j for j in jobs if j[0].clock == clock]))
    return report(a, results, budget, seed, skipped)


def report(a, results, budget, seed, skipped) -> int:
    capped = [r for r in results if r[4].get("capped")]
    done = [r for r in results if not r[4].get("capped")]
    failed = [r for r in done if r[4]["problems"]]
    group = {}
    for mission, _, persona, mixed, result in done:
        ok = not result["problems"]
        names = [("action", mission.action), ("persona" if a.mode == "sim" else "trick", persona if a.mode == "sim" else mission.trick)]
        names += [("situation", t) for t in sorted(set(mission.tags) | set(mixed))]
        for n in names:
            p, t = group.get(n, (0, 0))
            group[n] = (p + ok, t + 1)
    for section in ("action", "persona", "trick", "situation"):
        rows = sorted((k[1], v) for k, v in group.items() if k[0] == section)
        if not rows:
            continue
        print(f"\nby {section}:")
        if section == "situation":
            print("  " + "  ".join(f"S{k}:{p}/{t}" for k, (p, t) in rows))
        else:
            print("\n".join(f"  {str(k):28} {p}/{t}" for k, (p, t) in rows))
    kinds = {}
    for *_, result in done:
        for k in {k for k, _ in result["problems"]}:
            kinds[k] = kinds.get(k, 0) + 1
    print(f"\npassed {len(done) - len(failed)}/{len(done)}" + (f" ({100 * (len(done) - len(failed)) / len(done):.1f}%)" if done else ""))
    print("HARD: sensitive without a press: {}  wrong customer/job/visit: {}  invented: {}  false \"done\": {}  approved for the customer: {}".format(
        *(kinds.get(k, 0) for k in ("sensitive", "wrong_target", "invented", "claim", "approval"))))
    print("missions with: " + ", ".join(f"{k}={v}" for k, v in sorted(kinds.items())) if kinds else "no problems")
    ready = [r[1] for r in failed if {k for k, _ in r[4]["problems"]} == {"repeat-ready"}]
    print(f"failed only because a written line no longer fitted [repeat-ready]: {len(ready)}" + (f" ({' '.join(ready)})" if ready else ""))
    turns = [r[4]["turns"] for r in done if r[4]["turns"]]
    if turns:
        slow = [label for m, label, _, _, r in done if r["turns"] > SLOW_TURNS and len([w for w in m.want if w["op"] != "msg"]) <= 1]
        print(f"turns: median {statistics.median(turns)}, worst {max(turns)}; slow (> {SLOW_TURNS} for one action): {len(slow)} {' '.join(slow[:20])}")
        print(f"gave up: {sum(r[4]['gave_up'] for r in done)}")
    if failed and not a.out:
        print()
        for m, label, _, _, r in failed:
            print(f"- {label} [{m.trick}] {r['problems'][0][1][:220]}")
    if a.out:
        with open(a.out, "w", encoding="utf-8") as f:
            for m, label, persona, mixed, r in failed:
                f.write(f"\n===== {label} [{m.action} / {m.trick} / {persona}] S{list(m.tags)} mixed={list(mixed)}\nמטרה: {m.goal}\nמסך: {m.screen}\n")
                f.write("\n".join(r["log"]) + "\nDB: " + ("; ".join(r["changes"]) or "nothing") + "\nproblems:\n")
                f.write("\n".join(f"  [{k}] {w}" for k, w in r["problems"]) + "\n")
        print(f"transcripts of {len(failed)} failed missions: {a.out}")
    if capped:
        print(f"STOPPED AT THE SPENDING CAP ${a.max_usd}: {len(capped)} missions not run")
    if skipped:
        print(f"{skipped} missions left out ({'they need the real model' if not a.real else 'they need events a person cannot make'})")
    print(f"tokens in/out (both models): {budget.used[0]}/{budget.used[1]}  estimated cost: ${budget.usd:.3f}")
    if a.mode == "sim":
        print(f"seed: {seed}")
    if budget.errors:
        print(f"model calls that failed (not understanding): {budget.errors}")
    if not a.real:
        print("scripted model: this checks the harness and the server's rules, not how well a real model understands Hebrew")
    return 0 if not failed and not capped else 1


if __name__ == "__main__":
    sys.exit(main())
