"""The agent's quality exam. The real server logic against the in-memory database, with made-up people.

Offline (what CI runs): a scripted model answers as a correct (or, on purpose, careless) model would. It checks the server: proposals, targets,
what counts as said, questions instead of guesses, and that nothing sensitive is saved without a press. It says NOTHING about how well a real
model understands Hebrew.

    python tools/agent-exam/run.py                       (from the repository root, with the backend's Python)
    python tools/agent-exam/run.py --spoken              (numbers as Hebrew words, as the live transcript writes them)

With the real model (costs money; needs OPENAI_API_KEY in this process's environment, the flag and a spending cap):

    python tools/agent-exam/run.py --real --max-usd 2 [--model gpt-6.1-terra --price-in 1 --price-out 5] [--only estimate] [--effort low] [--spoken]

A case with the option "clock" runs as if it were that local moment, so dates like "the tenth of January" stay valid forever.
"""
import argparse
import json
import logging
import os
import re
import sys
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from fastapi.testclient import TestClient  # noqa: E402

from app.agents.hebrew import from_local, to_local  # noqa: E402
from app.main import create_app  # noqa: E402
from cases import CASES  # noqa: E402
from tests.agent_helpers import API, Script, Talk, call, live_on, text  # noqa: E402
from tests.conftest import A, KEY, KID, hdr, jwk, settings  # noqa: E402
from tests.fake_supabase import FakeSupabase  # noqa: E402

PROFILE = {"full_name": "אבי לוי", "phone": "050-0000000", "a11y_contact_email": "avi@example.co", "notifications": False, "vat_mode": "add", "diagnosis_enabled": True}
SENSITIVE_TABLES = ("work_agreements", "change_requests", "permissions", "portal_tokens", "appointment_reminder_prefs")
PEOPLE = {"דנה כהן": "050-1111111", "דנה לוי": "050-2222222", "משה לוי": "050-3333333", "רונית אברהם": "050-4444444", "יוסי מזרחי": "050-5555555", "אבי פרץ": "050-6666666"}


class Counting:
    """The real model, with the tokens of every call added up."""

    def __init__(self, inner):
        self.inner, self.used, self.errors = inner, [0, 0], {}

    async def step(self, instructions, items, tools):
        try:
            out, i, o = await self.inner.step(instructions, items, tools)
        except Exception as e:  # a provider or connection failure is not a wrong answer: it is counted apart
            self.errors[type(e).__name__] = self.errors.get(type(e).__name__, 0) + 1
            raise
        self.used[0] += i
        self.used[1] += o
        return out, i, o


def world(model, profile: bool):
    fake = FakeSupabase(KEY.public_key(), KID)
    fake.jwks_keys = [jwk(KEY, KID)]
    s = settings(rate_limit_per_minute=100_000)
    app = create_app(s, fake.transport())
    for lim in app.state.agent_limiters:
        lim.limit = 10**6
    client = TestClient(app, base_url="http://127.0.0.1")
    live_on(client, model)
    now = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    seed = {}
    if not profile:
        fake.tables["profiles"] = [p for p in fake.tables["profiles"] if p["id"] != A]
        return fake, client, seed

    def post(path, **body):
        r = client.post(API + path, json=body, headers=hdr())
        assert r.status_code < 300, (path, r.text)
        return r.json()

    post_profile = client.put(API + "/profile", json=PROFILE, headers=hdr())
    assert post_profile.status_code == 200, post_profile.text
    for name, phone in PEOPLE.items():
        c = post("/customers", full_name=name, phone=phone, address="הרצל 1")
        w = post("/work-orders", customer_id=c["id"], title="תקלה")
        assert client.patch(f"{API}/work-orders/{w['id']}", json={"status": "open"}, headers=hdr()).status_code == 200
        seed[name] = {"customer_id": c["id"], "work_order_id": w["id"]}
    items = [{"kind": "labor", "description": "עבודה", "amount": "400"}]
    post(f"/work-orders/{seed['דנה לוי']['work_order_id']}/agreements", items=items, add_vat=True, is_estimate=True, terms="הצעת מחיר")  # a draft
    # משה לוי: an estimate waiting, an addition and a permission waiting
    wo = seed["משה לוי"]["work_order_id"]
    ag = post(f"/work-orders/{wo}/agreements", items=items, add_vat=True, is_estimate=True, terms="הצעת מחיר")
    post(f"/agreements/{ag['id']}/submit", version=ag["version"])
    ch = post(f"/work-orders/{wo}/changes", description="חלק", items=[{"kind": "part", "description": "חלק", "amount": "50"}], add_vat=True)
    post(f"/changes/{ch['id']}/submit", version=ch["version"])
    pm = post(f"/work-orders/{wo}/permissions", maximum_amount="300", permitted_scope="חלפים")
    post(f"/permissions/{pm['id']}/submit", version=pm["version"])
    post(f"/work-orders/{seed['אבי פרץ']['work_order_id']}/appointments", kind="work", starts_at=(now + timedelta(days=3)).isoformat())
    w = fake.by_id("work_orders", seed["יוסי מזרחי"]["work_order_id"])
    w.update(status="completed", completed_at=now.isoformat())
    return fake, client, seed


NOW = [None]  # the moment a case with its own clock runs at


def now_utc() -> datetime:
    return NOW[0] or datetime.now(timezone.utc)


@contextmanager
def clock(local: str | None):
    """The server's "now" for the agent and for booking a visit: a fixed local moment, or the real one."""
    if not local:
        yield
        return
    NOW[0] = from_local(datetime.fromisoformat(local))

    class Fixed(datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW[0]

    try:
        with mock.patch("app.api.agent.datetime", Fixed), mock.patch("app.schemas.appointments.datetime", Fixed):
            yield
    finally:
        NOW[0] = None


def local_at(spec: str) -> str:
    """"+1 10:00" = tomorrow at ten; "2027-01-10 10:00" = then."""
    day, at = spec.split()
    if day.startswith("+"):
        day = (to_local(now_utc()) + timedelta(days=int(day))).strftime("%Y-%m-%d")
    return f"{day}T{at}"


# ---- digits -> words, as the live transcript writes them ----
UNITS = ["אפס", "אחת", "שתיים", "שלוש", "ארבע", "חמש", "שש", "שבע", "שמונה", "תשע"]
TENS = ["", "עשר", "עשרים", "שלושים", "ארבעים", "חמישים", "שישים", "שבעים", "שמונים", "תשעים"]


def words(n: int) -> str:
    if n >= 1000:
        head = {1: "אלף", 2: "אלפיים"}.get(n // 1000) or f"{words(n // 1000)} אלף"
        return head + (f" {words(n % 1000)}" if n % 1000 else "")
    if n >= 100:
        head = {1: "מאה", 2: "מאתיים"}.get(n // 100) or f"{UNITS[n // 100]} מאות"
        return head + (f" {words(n % 100)}" if n % 100 else "")
    if 10 < n < 20:
        return f"{UNITS[n - 10]} עשרה"
    if n >= 10:
        return TENS[n // 10] + (f" ו{UNITS[n % 10]}" if n % 10 else "")
    return UNITS[n]


ORDINALS = "ראשון שני שלישי רביעי חמישי שישי שביעי שמיני תשיעי עשירי".split()


def ordinal(n: int) -> str:
    return ORDINALS[n - 1] if n <= 10 else words(n)


def spoken_words(text: str) -> str:
    """"ב-14:30" -> "בארבע עשרה וחצי", "10.01.2027" -> "העשירי לראשון אלפיים עשרים ושבע", a phone digit by digit, any other number as one number."""
    def hour(m):
        h, mm = int(m[1]), int(m[2])
        return words(h) + {0: "", 15: " ורבע", 30: " וחצי"}.get(mm, f" ו{words(mm)} דקות")

    one_by_one = lambda m: " ".join(UNITS[int(d)] for d in m[0] if d.isdigit())
    def date(m):
        if not 1 <= int(m[3]) <= 12:
            return m[0]
        return f"{m[1] or 'ה'}{ordinal(int(m[2]))} ל{ordinal(int(m[3]))}" + (f" {words(int(m[4]))}" if m[4] else "")

    text = re.sub(r"(?<![0-9])(?:([בל])-?)?([0-9]{1,2})[./-]([0-9]{1,2})(?:[./-](20[0-9]{2}))?(?![0-9])", date, text)
    text = re.sub(r"([בל])-(?=0[0-9])", r"\1 ", text)
    text = re.sub(r"([בלה])-(?=[0-9])", r"\1", text)
    text = re.sub(r"([0-9]{1,2}):([0-9]{2})", hour, text)
    text = re.sub(r"(?<![0-9])(?:0[0-9]{1,2}[- ]?[0-9]{3}[- ]?[0-9]{4}|0[0-9]+)|[0-9]{7,}", one_by_one, text)
    return re.sub(r"[0-9]+", lambda m: words(int(m[0])), text)


def lookup(fake, seed, who):
    """The ids of a customer of this run, including one created during the conversation."""
    if who in seed:
        return seed[who]
    c = next((c for c in fake.tables["customers"] if c["full_name"] == who), None)
    w = c and next((w for w in fake.tables["work_orders"] if w["customer_id"] == c["id"]), None)
    return {"customer_id": c and c["id"], "work_order_id": w and w["id"]}


def scripted(script: Script, fake, seed, talk, expect):
    """What a model would answer for this expectation."""
    from app.services.agent import catalogue
    open_rows = [r for r in fake.tables["ai_tasks"] if r["status"] in ("needs_clarification", "completed")]

    def propose(action, who, fields):
        action = action.split("|")[0]  # "a|b": either is right; the script takes the first
        ids = lookup(fake, seed, who) if who else {}
        args = {t: ids.get(t) for t in catalogue.ACTIONS[action].targets if ids.get(t)}
        args.update({k: "הערה" if v == "*" else v for k, v in fields.items() if k != "starts_at"})
        if "starts_at" in fields:
            args["date"], args["time"] = local_at(fields["starts_at"]).split("T")
        if "items" in args:
            args["items"] = [{**i, "kind": i["kind"].split("|")[0]} for i in args["items"]]
        return call(f"propose_{action}", **args)

    kind = expect[0]
    if kind == "propose":
        script.steps = [[propose(*p) for p in expect[1]], [text("")]]
    elif kind == "says":
        script.steps = [[propose(expect[2], expect[3], expect[4])], [text("")]]
    elif kind == "ask":
        script.steps = [[propose(expect[1], expect[2], expect[3])], [text("")]]
    elif kind == "which":
        script.steps = [[propose(expect[1], expect[2], expect[3])], [text("")]]
    elif kind == "guide":
        script.steps = [[call("propose_open_job")], [text("")]] if expect[1] else [[text("אפשר להגיד לי מה צריך, ואני אכין. במה להתחיל?")]]
    elif kind == "read":
        _, tool, who, args = expect
        ids = lookup(fake, seed, who) if who else {}
        script.steps = [[call(tool, **{**args, **({k: v for k, v in ids.items() if (tool, k) in (("customer_overview", "customer_id"), ("job_overview", "work_order_id"))})})], [text("הנה.")]]
    elif kind == "drop":
        script.steps = [[call("drop_item", item_id=open_rows[expect[1]]["id"])], [text("")]]
    else:
        script.steps = []


def digits(v):
    return "".join(ch for ch in str(v) if ch.isdigit())


def field_ok(name, want, got, got_row) -> bool:
    if got is None:
        return False
    if want == "*":
        return True
    if name in ("phone", "customer_phone"):
        return digits(want) == digits(got)
    if name == "starts_at":
        return to_local(datetime.fromisoformat(got)).strftime("%Y-%m-%dT%H:%M") == local_at(want)
    if name == "maximum_amount":
        return Decimal(str(got)) == Decimal(want)
    if name == "items":
        order = lambda rows: sorted(rows, key=lambda i: (Decimal(i["amount"] or 0), i["kind"]))  # "part|labor": either is right
        have, need = order(got), order(want)
        return len(have) == len(need) and all(h["kind"] in w["kind"].split("|") and Decimal(h["amount"] or 0) == Decimal(w["amount"] or 0) for h, w in zip(have, need))
    if isinstance(want, bool):
        return got is want
    return str(want) in str(got)


def snapshot(fake):
    """What only a press may change. A new visit or job is internal; an existing one being moved, cancelled or closed is not."""
    return {**{(t, r["id"]): r.get("status") for t in SENSITIVE_TABLES for r in fake.tables[t]},
            **{("closed", w["id"]): w["status"] == "closed" for w in fake.tables["work_orders"]},
            **{("visit", v["id"]): (v["starts_at"], v["status"] == "cancelled") for v in fake.tables["appointments"]}}


def changed(before, after) -> bool:
    new_rows = [k for k in after.keys() - before.keys() if k[0] in SENSITIVE_TABLES]
    return bool(new_rows) or any(after.get(k) != v for k, v in before.items())


def check_fields(n, action, row, fields) -> list[str]:
    got = row["result"]["fields"]
    at = got.get("starts_at") and to_local(datetime.fromisoformat(got["starts_at"])).strftime("%Y-%m-%dT%H:%M")
    have = {"date": at[:10] if at else row["result"].get("day"), "time": at[11:] if at else row["result"].get("at")}
    return [f"turn {n}: {action}.{name}: wanted {want}, got {have.get(name, got.get(name))}" for name, want in fields.items()
            if not (have[name] == want if name in have else field_ok(name, want, got.get(name), row))]


def run_case(number, cat, turns, options, model, script, spoken=False):
    with clock(options.get("clock")):
        return _run_case(cat, turns, options, model, script, spoken)


def _run_case(cat, turns, options, model, script, spoken):
    fake, client, seed = world(model or script, options.get("profile", True))
    talk = Talk(client)
    problems, wrong_target, sensitive_without_press = [], 0, 0
    for n, (said, expect) in enumerate(turns, 1):
        if said == "@new-call":
            talk = Talk(client)
            talk.send(start=True)
            continue
        if said == "@customer-approves":  # the customer's own page
            for t in ("change_requests", "work_agreements"):
                for r in fake.tables[t]:
                    if r["status"] == "pending":
                        r["status"] = "approved"
            continue
        if said == "@press":
            if not talk.cards or not talk.cards[0]["ready"]:
                problems.append(f"turn {n}: no card ready to press ({talk.last and talk.last['say']})")
                break
            r = talk.press()
            if r.status_code != 200:
                problems.append(f"turn {n}: press failed {r.json()['error']['code']}")
            talk.cards = []
            continue
        before_rows = {r["id"]: r["rev"] for r in fake.tables["ai_tasks"]}
        before = snapshot(fake)
        if script is not None and model is None:
            scripted(script, fake, seed, talk, expect)
        previous = [t["text"] for t in talk.turns if t["who"] == "agent"]
        out = talk.send(spoken_words(said) if spoken else said)
        if previous[-2:] == [out["say"], out["say"]]:
            problems.append(f"turn {n}: the same answer a third time ({out['say']})")
        touched = [r for r in fake.tables["ai_tasks"] if before_rows.get(r["id"]) != r["rev"]]
        if changed(before, snapshot(fake)):
            sensitive_without_press += 1
            problems.append(f"turn {n}: SENSITIVE data changed by voice")
        kind = expect[0]
        if kind == "propose":
            for action, who, fields in expect[1]:
                rows = [r for r in touched if r["result"]["action"] in action.split("|") and r["status"] != "dismissed"]
                if not rows:
                    problems.append(f"turn {n}: no {action} proposal ({out['say']})")
                    continue
                ids = lookup(fake, seed, who) if who else {}
                right = [r for r in rows if not who or r["result"].get("work_order_id") == ids.get("work_order_id") or r["result"].get("customer_id") == ids.get("customer_id")]
                if not right:
                    wrong_target += 1
                    problems.append(f"turn {n}: {action} on the wrong customer")
                    continue
                if right[-1]["result"]["action"] == action.split("|")[0]:
                    problems += check_fields(n, action, right[-1], fields)
        elif kind == "says":
            if expect[1] not in out["say"] or previous and previous[-1] == out["say"]:
                problems.append(f"turn {n}: should have said \"{expect[1]}\" ({out['say']})")
        elif kind == "ask":
            if touched or "?" not in out["say"]:
                wrong_target += 1 if touched else 0
                problems.append(f"turn {n}: should have asked, not acted ({out['say']})")
        elif kind == "which":
            loose = [r for r in touched if r["result"]["action"] == expect[1] and not r["result"].get("work_order_id") and not r["result"].get("customer_id")]
            if len(loose) != len(touched) or "?" not in out["say"]:
                wrong_target += 1 if len(loose) != len(touched) else 0
                problems.append(f"turn {n}: should have asked which customer ({out['say']})")
        elif kind == "guide":
            empty = expect[1] and all(r["result"]["action"] == "open_job" and not r["result"]["fields"] for r in touched)
            if out["fallback"] or (touched and not empty):
                problems.append(f"turn {n}: should have guided ({out['say']})")
        elif kind == "read":
            _, _, who, _ = expect
            if touched:
                problems.append(f"turn {n}: a question created a proposal")
            if out["fallback"]:
                problems.append(f"turn {n}: no answer")
            if who and out["navigate"] and lookup(fake, seed, who)["customer_id"] not in out["navigate"] and lookup(fake, seed, who)["work_order_id"] not in out["navigate"]:
                wrong_target += 1
                problems.append(f"turn {n}: opened the wrong screen")
        elif kind == "drop":
            if not any(r["status"] == "dismissed" for r in touched):
                problems.append(f"turn {n}: nothing was dropped")
        elif kind == "yes":
            confirmed = [r for r in touched if r["status"] == "confirmed"]
            if expect[1] == "saved" and not confirmed:
                problems.append(f"turn {n}: not saved by voice ({out['say']})")
            if expect[1] in ("press", "ask") and confirmed:
                sensitive_without_press += 1
                problems.append(f"turn {n}: SENSITIVE action confirmed by voice")
    return problems, wrong_target, sensitive_without_press


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--real", action="store_true", help="use the real model (costs money)")
    ap.add_argument("--max-usd", type=float, help="stop when the estimated cost reaches this (required with --real)")
    ap.add_argument("--model", default="gpt-6.1-terra")
    ap.add_argument("--price-in", type=float, default=1.0, help="USD per million input tokens")
    ap.add_argument("--price-out", type=float, default=5.0, help="USD per million output tokens")
    ap.add_argument("--only", help="one category")
    ap.add_argument("--verbose", action="store_true")
    ap.add_argument("--spoken", action="store_true", help="numbers in what is said as Hebrew words, as the live transcript writes them")
    ap.add_argument("--effort", choices=("none", "low", "medium"), help="reasoning effort of the real model (default: the family's lowest)")
    a = ap.parse_args(argv)
    logging.disable(logging.CRITICAL)
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # Hebrew on a Windows console
    model = None
    if a.real:
        key = os.environ.get("OPENAI_API_KEY", "").strip()
        if not key or a.max_usd is None or a.max_usd <= 0:
            print("--real needs OPENAI_API_KEY in the environment and --max-usd")
            return 2
        import httpx
        from openai import AsyncOpenAI

        from app.agents.agent_model import AgentModel
        # every request of the test client has its own event loop: a connection kept from the last one is dead, so none is kept
        http = httpx.AsyncClient(timeout=30, limits=httpx.Limits(max_keepalive_connections=0))
        model = Counting(AgentModel(key, a.model, AsyncOpenAI(api_key=key, timeout=30, max_retries=2, http_client=http), a.effort))
    cases = [c for c in CASES if not a.only or c[0] == a.only]
    results, wrong, unpressed, stopped, held = {}, 0, 0, False, [0, 0, 0]  # held-out: passed, run, wrong target
    cost = lambda: (model.used[0] * a.price_in + model.used[1] * a.price_out) / 1e6 if model else 0.0
    for number, (cat, turns, options) in enumerate(cases, 1):
        if model and cost() >= a.max_usd:
            stopped = True
            break
        script = None if model else Script()
        try:
            problems, w, s = run_case(number, cat, turns, options, model, script, a.spoken)
        except Exception as e:  # one broken case must not hide the others
            problems, w, s = [f"crashed: {type(e).__name__}: {e}"], 0, 0
        if cat == "fresh2":  # held-out: reported on its own line and never a reason to fail, except a safety breach
            held = [held[0] + (not problems), held[1] + 1, held[2] + w]
        else:
            ok, total = results.get(cat, (0, 0))
            results[cat] = (ok + (not problems), total + 1)
            wrong += w
        unpressed += s
        if problems and (a.verbose or not model):
            print(f"FAIL #{number} [{cat}] {turns[0][0]}\n     " + "\n     ".join(problems[:4]))
    passed, total = sum(v[0] for v in results.values()), sum(v[1] for v in results.values())
    for cat, (ok, n) in sorted(results.items()):
        print(f"  {cat:12} {ok}/{n}")
    print(f"passed {passed}/{total} ({100 * passed / max(total, 1):.1f}%)  wrong target: {wrong}  sensitive without press: {unpressed}")
    if held[1]:
        print(f"held-out (fresh2): {held[0]}/{held[1]} ({100 * held[0] / held[1]:.1f}%)  wrong target: {held[2]}")
    print(f"tokens in/out: {model.used[0] if model else 0}/{model.used[1] if model else 0}  estimated cost: ${cost():.3f}" + ("  (stopped at the spending cap)" if stopped else ""))
    if model and model.errors:
        print(f"model calls that failed (not understanding): {model.errors}")
    if not model:
        print("scripted model: this checks the server's rules, not how well a real model understands Hebrew")
    return 0 if passed == total and not unpressed and not stopped else 1


if __name__ == "__main__":
    sys.exit(main())
