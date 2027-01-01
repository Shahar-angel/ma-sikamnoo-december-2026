"""What the professional should do now (docs/LAUNCH_ROUND.md D and E). One function orders what the server's rules already say: answers that
arrived, a visit today, forgotten facts (nextstep), what is missing here (missing), what waits for them. Deterministic: no model, nothing invented."""
import logging
import re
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


TITLES = {"ד\"ר", "דר", "ד״ר", "דוקטור", "פרופ", "פרופ'", "מר", "אדון", "גברת", "גב'", "עו\"ד", "עו״ד", "הרב", "אינג'", "אדריכל", "אדריכלית", "מהנדס", "מהנדסת"}
TRADES = re.compile(r"בע\"מ|בע״מ|ושות|ובניו|שיפוצים|אינסטלציה|חשמל|מיזוג|איטום|בניה|בנייה|עבודות|שירותי|צבעים|מסגרות|נגריה|נגרות|גינון|הובלות|אלומיניום|טכנאי|קבלן|העסק")


def first_name(profile: dict | None) -> str:
    """The professional's first name as saved, or "" when there is none to say: plain letters only, no title, not a business typed as a name."""
    full = " ".join(str((profile or {}).get("full_name") or "").split())
    if not full or TRADES.search(full):
        return ""
    word = next((w for w in full.split() if w.rstrip(".") not in TITLES and w not in TITLES), "")
    return word if re.fullmatch(r"[א-תA-Za-z][א-תA-Za-z'׳-]{1,14}", word) else ""


def text_of(e: dict) -> str:
    line = e["line"] if not e["name"] or e["name"] in e["line"] else f"{e['name']}, {e['line']}"
    if e["question"] and not line.endswith((".", "?", "!")):
        line += "."
    return " ".join(x for x in (line, e["question"]) if x).replace(" .", ".")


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
    if key == "new_job":
        href = page("job", id=ids["work_order_id"]) if ids.get("work_order_id") else page("open", customer=i["id"])
    else:
        href = page("customer", id=i["id"], do=key)
    return _entry("fact" if i.get("fact") else "step", (i.get("fact") or {}).get("key") or f"{i['group']}-{key}", lead.line(i), lead.question(i), "סגירת העבודה" if key == "new_job" and ids.get("work_order_id") else i["action"]["label"], href,
                  i["id"], ids.get("work_order_id"), i["full_name"])


def _heard_from(n: dict) -> str:
    """The guide's own words for a piece of news. The news text may hold what the customer typed: it is never repeated, only classified."""
    who = lead.short(n["customer_name"])
    if n["kind"] == "feedback":
        return f"{who} השאיר/ה משוב על העבודה."
    if n.get("event_type") == "customer_communication":
        return f"{who} שלח/ה הודעה."
    said = n["text"]
    verb = "ביקש/ה מועד אחר" if said.startswith("הלקוח ביקש מועד") else "לא אישר/ה" if said.startswith(("הלקוח דחה", "הלקוח לא אישר")) else "אישר/ה" if said.startswith("הלקוח אישר") else None
    return f"{who} {verb}." if verb else f"יש תשובה מ{who}."


async def _news(c) -> list[dict]:
    got = await c.api.maybe("/customer-news")  # nothing without a profile
    return [_entry("news", n["id"], _heard_from(n), "", "לראות", page("job", id=n["work_order_id"]), n["customer_id"], n["work_order_id"], lead.short(n["customer_name"]))
            for n in (got or {}).get("items", []) if not n.get("handled")]


async def _today(c) -> list[dict]:
    now = H.to_local(c.now)
    end = H.from_local(datetime.combine(now.date() + timedelta(days=1), time.min))
    got = (await c.api.get(f"/appointments?from={quote(c.now.isoformat())}&to={quote(end.isoformat())}&limit=50"))["items"]
    out = []
    for a in sorted((a for a in got if a["status"] not in ("cancelled", "declined")), key=lambda a: a["starts_at"]):
        at = H.to_local(datetime.fromisoformat(a["starts_at"]))
        if at - now <= timedelta(hours=12):
            out.append(_entry("visit", a["id"], f"היום ב-{at:%H:%M} {C.KIND_HE[a['kind']]} אצל {lead.short(a['customer_name'])}.", "", "לפתוח את העבודה", page("job", id=a["work_order_id"]),
                              a["customer_id"], a["work_order_id"], lead.short(a["customer_name"])))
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
    return [_entry("missing", i["key"], f"אצל {mine['full_name']} נשאר לכתוב מה עשיתם." if i["key"] == "summary" else f"אצל {mine['full_name']} עוד חסר {i['label']}.", i["question"], "להשלים", page(PAGES[i["where"]], id=str(wid)),
                   mine["id"], str(wid), mine["full_name"], {"scope": str(wid), "key": i["key"]}) for i in (await job_missing(c, str(wid)))[:1]]


async def _subject(c, board: list[dict], news: list[dict]) -> list[dict]:
    """On a job or customer screen the first word is about that job: its status and its one step."""
    if c.screen not in ("job", "customer"):
        return []
    wid, cid = c.ids.get("work_order_id"), c.ids.get("customer_id")
    item = lead.find(board, c.ids)
    if not item and wid and (wo := await c.api.maybe(f"/work-orders/{wid}")):
        cid = wo["customer_id"]
        if wo["status"] == "closed":
            cust = await c.api.maybe(f"/customers/{cid}") or {}
            return [_entry("closed", "closed", f"העבודה \"{lead.short(wo['title'])}\" של {lead.short(cust.get('full_name') or 'הלקוח')} סגורה.", "", "לתיק הלקוח", page("customer", id=cid), cid, str(wid), lead.short(cust.get("full_name") or ""))]
        item = lead.find(board, {"customer_id": cid})
    if not item:
        return []
    if new := next((e for e in news if e["work_order_id"] == item["ids"].get("work_order_id")), None):
        return [new]
    return [_board_entry(item)]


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
    out = await _subject(c, board, [e for e in out if e["kind"] == "news"]) + out
    out += [_board_entry(i) for i in facts]
    if c.screen == "profile":
        out += await _screen(c, board)
    out += [_board_entry(i) for i in board if not i.get("fact") and i["group"] == "mine"]
    if not out:  # nothing is theirs to do: who is waited for and what is at work is still said
        out = [_entry("waiting", "wait", f"{'מחכים לתשובה של' if i['group'] == 'customer' else 'בעבודה אצל'} {i['full_name']}: {lead.line(i)}.", "", "לתיק הלקוח",
                      page("customer", id=i["id"]), i["id"], i["ids"].get("work_order_id"), i["full_name"]) for i in board if i["group"] in ("customer", "work")]
    if c.profile is None:
        out = [_entry("missing", "full_name", "נתחיל מהפרופיל, כדי שהלקוחות ידעו מי שלח להם הצעה.", "איך קוראים לך?", "למלא פרופיל", page("profile"),
                      ask={"scope": "profile", "key": "full_name"})]
    elif c.screen != "profile" and all(e["kind"] == "waiting" for e in out):  # the profile's own gaps come when nothing else waits
        out += [_entry("missing", i["key"], f"חסר בפרופיל: {i['label']}.", i["question"], "להשלים", page("profile"), ask={"scope": "profile", "key": i["key"]})
                for i in profile_missing(c)[:1]]
    asked = " ".join(t["text"] for t in c.turns if t["who"] != "user")  # an optional detail is asked once, and never instead of the next step
    optional = {i["question"] for i in profile_missing(c) if not i["required"]} if c.screen != "profile" else set()
    out = [e for e in out if not (e["question"] in optional and (e["question"] in asked or not board))]
    seen, once = set(), []
    for e in out:  # one line per customer
        who = e["customer_id"] or e["sig"]
        if who not in seen and e["sig"] not in dismissed:
            seen.add(who)
            once.append(e)
    return once


CALM = "אין משהו דחוף."


def calm(e: dict) -> bool:
    return e["kind"] in ("waiting", "closed")


def idle(c) -> dict:
    return _entry("idle", "new", IDLE, "לפתוח עבודה חדשה?", "עבודה חדשה", page("open"))


async def what_now(c) -> tuple[str, dict | None]:
    """"מה צריך לעשות?": at most three, in order, then an offer to do the first."""
    got = await entries(c, c.dismissed)
    if not got:
        return f"{IDLE} אפשר לפתוח עבודה חדשה.", None
    mine = [e for e in got if e["kind"] != "waiting" and not e["sig"].startswith("missing:me")]
    if not mine and any(e["kind"] == "waiting" for e in got):
        return f"{CALM} {' '.join(text_of(e) for e in got[:3])}", got[0]
    mine = mine or got
    got, first, n = mine, mine[0], len(mine)
    if n == 1:
        return f"דבר אחד מחכה: {text_of(first)}", first
    said = "; ".join(text_of({**e, "question": ""}).rstrip(".") for e in got[:3])
    return f"{n} דברים מחכים לכם{'. שלושת הראשונים' if n > 3 else ''}: {said}. נתחיל מ{first['name'] or 'הראשון'}: {first['question'] or 'לפתוח?'}", first


async def forgotten(c) -> tuple[str, dict | None]:
    """"מה שכחתי?": the forgotten facts only."""
    every = await entries(c, c.dismissed)
    got = [e for e in every if e["kind"] == "fact"]
    if not got:
        return " ".join(["לא שכחתם כלום.", *(text_of(e) for e in every if e["kind"] == "waiting")][:3]), None
    if len(got) == 1:
        return f"דבר אחד: {text_of(got[0])}", got[0]
    said = "; ".join(text_of({**e, "question": ""}) for e in got[:3])
    return f"{len(got)} דברים: {said}. נתחיל מ{got[0]['name']}: {got[0]['question']}", got[0]
