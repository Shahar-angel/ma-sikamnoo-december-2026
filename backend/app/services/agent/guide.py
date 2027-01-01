"""What the professional should do now (docs/LAUNCH_ROUND.md D and E). One function orders what the server's rules already say: answers that
arrived, a visit today, forgotten facts (nextstep), what is missing here (missing), what waits for them. Deterministic: no model, nothing invented."""
import logging
from datetime import datetime, time, timedelta
from urllib.parse import quote

from app.agents import hebrew as H
from app.services import missing as M
from app.services.agent import catalogue as C
from app.services.agent import lead

log = logging.getLogger("app.agent")
PAGES = {"customer": "job", "job": "job", "visit": "job", "note": "job", "estimate": "job", "changes": "job", "finish": "job", "profile": "profile"}
IDLE = "הכול מסודר."


def _entry(kind, key, line, question, label, href, cid=None, wid=None, name=None, ask=None) -> dict:
    return {"kind": kind, "key": key, "line": line, "question": question, "label": label, "href": href, "customer_id": cid, "work_order_id": wid, "name": name,
            "ask": ask, "sig": f"{kind}:{wid or cid or 'me'}:{key}"}


def text_of(e: dict) -> str:
    return " ".join(x for x in (e["line"] if not e["name"] or e["name"] in e["line"] else f"{e['name']}, {e['line']}", e["question"]) if x).replace(" .", ".")


def page(name: str, **ids) -> str:
    q = "&".join(f"{k}={v}" for k, v in ids.items() if v)
    return f"/pages/{name}.html" + (f"?{q}" if q else "")


async def job_missing(c, wid: str) -> list[dict]:
    """The one rule (services/missing), for a saved job, without what they said they do not have or want later."""
    wo = await c.api.maybe(f"/work-orders/{wid}")
    if not wo:
        return []
    found = await M.of_job(c.sb, wo, (c.profile or {}).get("diagnosis_enabled") is not False)
    if any(i["key"] == "address" for i in found) and (await c.api.maybe(f"/customers/{wo['customer_id']}") or {}).get("address"):
        found = [i for i in found if i["key"] != "address"]  # never ask what is known: the job is at the customer's address
    return [i for i in found if f"{wid}:{i['key']}" not in c.skipped]


def profile_missing(c) -> list[dict]:
    return [i for i in M.profile_missing(c.profile) if f"profile:{i['key']}" not in c.skipped]


def _board_entry(i: dict) -> dict:
    ids, key = i["ids"], i["action"]["key"]
    href = page("open", customer=i["id"]) if key == "new_job" else page("customer", id=i["id"], do=key)
    return _entry("fact" if i.get("fact") else "step", (i.get("fact") or {}).get("key") or f"{i['group']}-{key}", lead.line(i), lead.question(i), i["action"]["label"], href,
                  i["id"], ids.get("work_order_id"), i["full_name"])


async def _news(c) -> list[dict]:
    got = await c.api.maybe("/customer-news")  # nothing without a profile
    return [_entry("news", n["id"], n["text"], "", "לראות", page("job", id=n["work_order_id"]), n["customer_id"], n["work_order_id"], n["customer_name"])
            for n in (got or {}).get("items", []) if not n.get("handled")]


async def _today(c) -> list[dict]:
    now = H.to_local(c.now)
    end = H.from_local(datetime.combine(now.date() + timedelta(days=1), time.min))
    got = (await c.api.get(f"/appointments?from={quote(c.now.isoformat())}&to={quote(end.isoformat())}&limit=50"))["items"]
    out = []
    for a in sorted((a for a in got if a["status"] not in ("cancelled", "declined")), key=lambda a: a["starts_at"]):
        at = H.to_local(datetime.fromisoformat(a["starts_at"]))
        if at - now <= timedelta(hours=12):
            out.append(_entry("visit", a["id"], f"היום ב-{at:%H:%M} {C.KIND_HE[a['kind']]} אצל {a['customer_name']}.", "", "לפתוח את העבודה", page("job", id=a["work_order_id"]),
                              a["customer_id"], a["work_order_id"], a["customer_name"]))
    return out


async def _screen(c, board: list[dict]) -> list[dict]:
    """What is missing on the screen they are on."""
    if c.screen == "profile":
        return [_entry("missing", i["key"], f"חסר בפרופיל: {i['label']}.", i["question"], "להשלים", page("profile"), ask={"scope": "profile", "key": i["key"]})
                for i in profile_missing(c)[:1]]
    wid = c.ids.get("work_order_id")
    if not wid and c.ids.get("customer_id"):
        mine = next((i for i in board if i["id"] == str(c.ids["customer_id"])), None)
        wid = mine and mine["ids"].get("work_order_id")
    mine = wid and next((i for i in board if i["ids"].get("work_order_id") == str(wid)), None)
    if not mine:  # not theirs, or no open job
        return []
    return [_entry("missing", i["key"], f"{mine['full_name']}, חסר: {i['label']}.", i["question"], "להשלים", page(PAGES[i["where"]], id=str(wid)),
                   mine["id"], str(wid), mine["full_name"], {"scope": str(wid), "key": i["key"]}) for i in (await job_missing(c, str(wid)))[:1]]


async def entries(c, dismissed=()) -> list[dict]:
    """Most important first. A source that fails is left out: the screens never depend on the guide."""
    board = await lead.board(c)
    out = []
    facts = sorted((i for i in board if i.get("fact")), key=lambda i: (i["fact"]["rank"], -i["fact"]["days"]))
    for source in (_news(c), _today(c)):
        try:
            out += await source
        except Exception as e:
            log.warning("agent guide source failed: %s %s", type(e).__name__, getattr(e, "code", ""))
    for e in out:  # news carries the step of that customer
        i = e["kind"] == "news" and next((i for i in board if i["id"] == e["customer_id"]), None)
        if i and i["action"]["key"] != "new_job":
            e["question"] = lead.question(i)
    out += [_board_entry(i) for i in facts]
    out += await _screen(c, board)
    out += [_board_entry(i) for i in board if not i.get("fact") and i["group"] == "mine"]
    if c.profile is None:
        out = [_entry("missing", "full_name", "נתחיל מהפרופיל, כדי שהלקוחות ידעו מי שלח להם הצעה.", "איך קוראים לך?", "למלא פרופיל", page("profile"),
                      ask={"scope": "profile", "key": "full_name"})]
    elif c.screen != "profile" and not out:  # the profile's own gaps come when nothing else waits
        out = [_entry("missing", i["key"], f"חסר בפרופיל: {i['label']}.", i["question"], "להשלים", page("profile"), ask={"scope": "profile", "key": i["key"]})
               for i in profile_missing(c)[:1]]
    seen, once = set(), []
    for e in out:  # one line per customer
        who = e["customer_id"] or e["sig"]
        if who not in seen and e["sig"] not in dismissed:
            seen.add(who)
            once.append(e)
    return once


def idle(c) -> dict:
    return _entry("idle", "new", IDLE, "לפתוח עבודה חדשה?", "עבודה חדשה", page("open"))


async def what_now(c) -> tuple[str, dict | None]:
    """"מה צריך לעשות?": at most three, in order, then an offer to do the first."""
    got = await entries(c, c.dismissed)
    if not got:
        return f"{IDLE} אפשר לפתוח עבודה חדשה.", None
    first, n = got[0], len(got)
    if n == 1:
        return f"דבר אחד מחכה: {text_of(first)}", first
    said = "; ".join(text_of({**e, "question": ""}).rstrip(".") for e in got[:3])
    return f"{n} דברים מחכים לכם{'. שלושת הראשונים' if n > 3 else ''}: {said}. נתחיל מ{first['name'] or 'הראשון'}: {first['question'] or 'לפתוח?'}", first


async def forgotten(c) -> tuple[str, dict | None]:
    """"מה שכחתי?": the forgotten facts only."""
    got = [e for e in await entries(c, c.dismissed) if e["kind"] == "fact"]
    if not got:
        return "לא שכחתם כלום.", None
    if len(got) == 1:
        return f"דבר אחד: {text_of(got[0])}", got[0]
    said = "; ".join(text_of({**e, "question": ""}) for e in got[:3])
    return f"{len(got)} דברים: {said}. נתחיל מ{got[0]['name']}: {got[0]['question']}", got[0]
