"""Which job, visit or addition was meant. When more than one fits the action, the professional's words pick it ("השני", "של יום ראשון",
"בעשר", "האבחון", words of the title); otherwise the server asks, listing them. Never silently the first one."""
import re
from datetime import datetime, timedelta
from urllib.parse import quote

from app.agents import hebrew as H
from app.services.agent import catalogue as C
from app.services.agent.spoken import _date_evidence, day_he, variants

VISIT = ("cancel_visit", "move_visit", "send_visit", "set_reminders")
# action -> (table, statuses): it acts on a record inside the job
RECORDS = {"cancel_change": ("changes", ("draft", "pending")), "update_change": ("changes", ("draft", "pending")), "apply_permission": ("changes", ("draft", "pending")),
           "revoke_permission": ("permissions", ("draft", "pending", "approved")), "withdraw_estimate": ("agreements", ("pending",))}
STATUS = {"close_job": ("completed",), "start_work": ("open", "awaiting_action", "awaiting_customer_approval"),
          "finish_job": ("open", "awaiting_action", "awaiting_customer_approval", "in_progress"),
          "schedule_visit": ("open", "awaiting_action", "awaiting_customer_approval", "in_progress")}  # the database's own rule, known before the card
# said once, with the next step, when the customer has nothing this action could act on
NOTHING = {**dict.fromkeys(VISIT, "אין ביקור לשנות או לבטל"), "cancel_change": "אין תוספת פתוחה", "update_change": "אין תוספת פתוחה", "apply_permission": "אין תוספת ורשות שמתאימות",
           "revoke_permission": "אין רשות פעילה", "withdraw_estimate": "אין הצעה שמחכה ללקוח", "close_job": "אפשר לסגור רק עבודה שהסתיימה, ואין כזו",
           "start_work": "אין עבודה שמחכה להתחלה", "add_change": "אין עבודה פתוחה",
           "schedule_visit": "אי אפשר לקבוע ביקור: אין עבודה פתוחה (מה שהסתיים כבר לא מקבל ביקורים)"}
ORDINALS = {"הראשון": 0, "הראשונה": 0, "הקרוב": 0, "הקרובה": 0, "השני": 1, "השנייה": 1, "השניה": 1, "השלישי": 2, "השלישית": 2, "האחרון": -1, "האחרונה": -1}


async def candidates(c, action: str, cid: str) -> list[dict]:
    """[{"wo", "title", "appointment_id"?, "record_id"?, "at"?, "kind"?, "text"?}], visits in time order."""
    jobs = (await c.api.get(f"/customers/{cid}/history?limit=8"))["items"]
    if action in STATUS:
        live = [j for j in jobs if j["status"] in STATUS[action]]
        if not live and action == "finish_job":
            live = [j for j in jobs if j["status"] == "completed"]
    else:
        live = [j for j in jobs if j["status"] != "closed"]
    out = [{"wo": j["work_order_id"], "title": j["title"]} for j in live]
    if action in VISIT:
        visits = [{**job, "appointment_id": a["id"], "at": datetime.fromisoformat(a["starts_at"]), "kind": a["kind"]} for job in out
                  for a in await C.records(c, job["wo"], "appointments") if a["status"] not in ("cancelled", "declined")]
        visits.sort(key=lambda v: v["at"])
        return [v for v in visits if v["at"] > c.now] or visits[-1:]
    if action in RECORDS:
        table, statuses = RECORDS[action]
        out = [{**job, "record_id": r["id"], "text": r.get("description") or r.get("permitted_scope") or ""} for job in out
               for r in await C.records(c, job["wo"], table) if r["status"] in statuses]
        if action == "apply_permission":
            allowed = {j for j in {x["wo"] for x in out} if any(p["status"] == "approved" for p in await C.records(c, j, "permissions"))}
            out = [x for x in out if x["wo"] in allowed]
    if action == "send_estimate":
        ready = [job for job in out if any(a["status"] in ("draft", "rejected", "pending") for a in await C.records(c, job["wo"], "agreements"))]
        return ready or out
    return out


def _identifying(toks: list[str]) -> list[str]:
    """Without what the visit moves TO ("ליום שלישי", "לארבע", "למחר", "ל-12"): those say the new moment, not which visit."""
    out, i = [], 0
    while i < len(toks):
        t = toks[i]
        if t == "ליום":
            i += 2
        elif t == "ל" and toks[i + 1:i + 2] == ["-"]:
            i += 3
        elif t in ("למחר", "למחרתיים") or t[:1] == "ל" and (t[1:] in H.W or t[1:] in H.ORDINALS or t[1:] in H.BARE_DAY or t[1:] in H.MONTHS):
            i += 1
            while toks[i:i + 1] and toks[i] in ("עשרה", "עשר", "וחצי", "ורבע"):  # the rest of "לאחת עשרה"
                i += 1
        else:
            out.append(t)
            i += 1
    return out


def subject(c) -> list[str]:
    """What the professional said about the subject in hand, latest first: back to the last thing that was saved."""
    out = []
    for t in reversed(c.turns):
        if t["who"] == "user":
            out.append(t["text"])
        elif t["text"].startswith("נשמר"):
            break
    return out[:5]


def words_of(text: str) -> set:
    return {v for t in H.tokens(text) if len(t) > 1 and t not in H.QUERY_STOP for v in variants(t)}


def job_words(text: str) -> set:
    """words_of, and short nouns without their one-letter prefix too: "בגג" and "לגג" are "הגג"."""
    return words_of(text) | {t[1:] for t in H.tokens(text) if len(t) == 3 and t[0] in "הובלמש" and t not in H.QUERY_STOP}


def _clue(c, action: str, found: list[dict], said: str, keep) -> list[dict]:
    """One stretch of words: what of `found` it points at (`keep` decides what to do with a match)."""
    toks = [t for t in H.tokens(said) if t not in ORDINALS]  # "הביקור השני" is a place in the list, not the 2nd of the month
    if action == "move_visit":
        toks = _identifying(toks)
    local_now = H.to_local(c.now)
    words = job_words(" ".join(toks))
    if found and "at" in found[0]:
        local = lambda x: H.to_local(x["at"])
        if ev := _date_evidence(toks, local_now):
            found = keep(found, lambda x: any(local(x).day == d and (m is None or local(x).month == m) for d, m, _ in ev["explicit"]) if ev["explicit"]
                         else local(x).weekday() in ev["weekdays"] if ev["weekdays"] else local(x).date() in ev["exact"])
        when = H.find_time(toks, H.find_date(toks, local_now)[1])
        if isinstance(when, tuple):
            found = keep(found, lambda x: local(x).hour % 12 == when[0] % 12 and local(x).minute == when[1])
        if "אבחון" in words:
            found = keep(found, lambda x: x["kind"] == "diagnosis")
        elif "ביקור עבודה" in said or "ביקור העבודה" in said:
            found = keep(found, lambda x: x["kind"] == "work")
    # words that only some of them have: the title, or what the addition or permission is about
    described = [job_words(f"{x['title']} {x.get('text', '')}") for x in found]
    shared = set.intersection(*described) if len(described) > 1 else set()
    mine = {x["wo"] + x.get("record_id", "") + x.get("appointment_id", ""): d - shared for x, d in zip(found, described)}
    return keep(found, lambda x: mine.get(x["wo"] + x.get("record_id", "") + x.get("appointment_id", ""), set()) & words)


def narrow(c, action: str, found: list[dict]) -> list[dict]:
    """Keep what the words point at, the latest first, until one is left. "לא את של מחר" removes. A clue that fits nothing is ignored."""
    for said in subject(c):
        parts = [p.strip() for p in re.split(r"[,.;?!]", said) if p.strip()]
        for part in sorted(parts, key=lambda p: not p.startswith("לא ")):
            negated = part.startswith("לא ")

            def keep(items, test):
                hit = [x for x in items if bool(test(x)) != negated]
                return hit or items

            if negated and len(part.split()) == 1:
                continue
            found = _clue(c, action, found, part.removeprefix("לא ") if negated else part, keep)
        if len(found) <= 1:
            break
    return found


def ordinal(c, found: list[dict]) -> list[dict]:
    """"השני", "האחרון": a place in the list as it was read out."""
    for t in reversed(H.tokens(c.said.turns[-1] if c.said.turns else "")):
        n = ORDINALS.get(t)
        if n is not None and n < len(found):
            return [found[n]]
    return found


def label(x: dict, several_jobs: bool) -> str:
    if "at" in x:
        local = H.to_local(x["at"])
        return f"{C.KIND_HE[x['kind']]} ב{day_he(local.date())} בשעה {local:%H:%M}" + (f" ({x['title']})" if several_jobs else "")
    return f"\"{x.get('text') or x['title']}\""


def question(name: str, found: list[dict]) -> str:
    jobs = len({x["wo"] for x in found}) > 1
    what = "כמה ביקורים" if "at" in found[0] else "כמה עבודות" if "record_id" not in found[0] else "כמה דברים כאלה"
    return f"יש {what} אצל {name}: {', או '.join(label(x, jobs) for x in found[:3])}. לאיזה התכוונתם?"


async def pick(c, action: str, row: dict | None, targets: dict, cid: str) -> tuple[dict, dict | None, str | None]:
    """-> (targets, which, nothing). `which` = the question to keep on the item when it is not clear; `nothing` = said instead of a card."""
    old = row["result"] if row else {}
    found = await candidates(c, action, cid)
    if not found:
        return targets, None, NOTHING.get(action)
    key = "appointment_id" if action in VISIT else "record_id" if action in RECORDS else "wo"
    asked = old.get("choices")
    if asked:  # the answer to "which one?": among those that were listed, in that order
        found = [x for ref in asked for x in found if x[key] == ref] or found
    screen_job = c.ids.get("work_order_id")
    if action.startswith("send_") and re.search("שוב|לא קיבל|לא נפתח|לא הגיע|מחדש", c.said.turns[-1] if c.said.turns else ""):
        found = [x for x in found if x["wo"] == screen_job] or found  # "send it again" is about the job in front of them
    hit = narrow(c, action, found)
    if len(hit) > 1 and (asked or action in VISIT):
        hit = ordinal(c, hit)
    chosen = old.get("appointment_id" if action in VISIT else "record_id" if action in RECORDS else "work_order_id")
    if len(hit) > 1 and chosen:  # already settled on this item: what is said now is about something else of it
        hit = [x for x in hit if x[key] == chosen] or hit
    if len(hit) > 1 and (screen := c.ids.get("work_order_id")):  # the job open on screen, among the customer that is meant
        hit = [x for x in hit if x["wo"] == screen] or hit
    if len(hit) == 1:
        x = hit[0]
        return {**targets, "work_order_id": x["wo"], **{k: x[k] for k in ("appointment_id", "record_id") if k in x}}, None, None
    return ({k: v for k, v in targets.items() if k == "customer_id"},
            {"key": "appointment_id" if action in VISIT else "work_order_id", "choices": [x[key] for x in hit[:3]], "found": hit}, None)


def _holder(c, hit: list[dict], inside: set) -> str | None:
    """Of several people named, the one in whose part of the words these values were said."""
    score, cur = {x["id"]: 0 for x in hit}, None
    for said in reversed(subject(c)):
        for part in re.split(r"[,.;]| ואז | וגם ", said):
            words = words_of(part)
            cur = next((x["id"] for x in hit if set(H.tokens(x["full_name"])) <= words), cur)
            if cur:
                score[cur] += len(inside & (words - set().union(*(set(H.tokens(x["full_name"])) for x in hit))))
    best = [i for i, n in score.items() if n and n == max(score.values())]
    return best[0] if len(best) == 1 else None


async def who(c, values: str, allow_screen: bool = True) -> tuple[str | None, str | None]:
    """The customer meant when the model named none -> (id, None), (None, question) or (None, None).
    Order: a name said in this subject, a street or a job that only one of them has, the screen."""
    # shortcut: the 100 newest customers and jobs; search by each word if a professional has more
    people = (await c.api.get("/customers?limit=100"))["items"]
    inside = words_of(values)
    jobs = [w for w in (await c.api.get("/work-orders?limit=100"))["items"] if w["status"] != "closed"]

    def pointed(said: str) -> set:
        """Customers that a street or a job title in these words points at."""
        words = job_words(said) - inside
        streets = {x["id"]: words & {t for t in H.tokens(x.get("address") or "") if not t.isdigit()} for x in people}
        ids = {i for i, w in streets.items() if w and re.search(r"(?<![א-ת])(מ|ב|ברחוב |מרחוב )" + "|".join(map(re.escape, w)), said)}
        return ids or {w["customer_id"] for w in jobs if words & job_words(w["title"])}

    for said in subject(c):  # several subjects in one breath: the name in the segment that holds these words
        for part in re.split(r"[,.;]| ואז | וגם ", said):
            words = words_of(part)
            named = [x["id"] for x in people if set(H.tokens(x["full_name"])) <= words]
            if len(named) == 1 and inside & (words - set().union(*(set(H.tokens(x["full_name"])) for x in people))):
                return named[0], None
    for said in subject(c):
        words = words_of(said)
        score = {x["id"]: len(words & set(H.tokens(x["full_name"]))) for x in people}
        best = max(score.values(), default=0)
        if best:
            hit = [x for x in people if score[x["id"]] == best]
            if len(hit) > 1:  # "דנה", and earlier or on screen which one
                rest = set().union(*(words_of(t) for t in subject(c)))
                more = [x for x in hit if len(rest & set(H.tokens(x["full_name"]))) > best]
                hit = more or [x for x in hit if x["id"] == await _on_screen(c)] or hit
            if len(hit) == 1:
                return hit[0]["id"], None
            for t in subject(c):  # "זאת מהרצל", "בגג": which of them
                if len(left := pointed(t) & {x["id"] for x in hit}) == 1:
                    return left.pop(), None
            whole = words_of(" ".join(subject(c)))
            if len({x["full_name"] for x in hit}) == len(hit) and all(set(H.tokens(x["full_name"])) <= whole for x in hit):
                return _holder(c, hit, inside), None  # two full names are two people, not one doubt
            return None, f"יש כמה לקוחות כאלה: {', '.join(x['full_name'] for x in hit[:3])}. למי הכוונה?"
    screen = await _on_screen(c) if allow_screen else None
    local_now = H.to_local(c.now)
    for said in subject(c):
        ids = pointed(said)
        if not ids and (ev := _date_evidence(H.tokens(said), local_now)) and ev["exact"]:
            got = await coming(c)
            ids = {x["customer_id"] for x in got if x["status"] not in ("cancelled", "declined") and H.to_local(datetime.fromisoformat(x["starts_at"])).date() in ev["exact"]}
            ids = ids if len(ids) == 1 else set()
        if ids:
            if screen in ids:
                return screen, None
            if len(ids) == 1:
                return next(iter(ids)), None
    return screen, None


async def _on_screen(c) -> str | None:
    if cid := c.ids.get("customer_id"):
        return cid
    wo = c.ids.get("work_order_id") and await c.api.maybe(f"/work-orders/{c.ids['work_order_id']}")
    return wo["customer_id"] if wo else None


async def coming(c, cancelled: bool = False) -> list[dict]:
    """Every visit from the start of today, two months ahead."""
    start = H.from_local(datetime.combine(H.to_local(c.now).date(), datetime.min.time()))
    q = f"/appointments?from={quote(start.isoformat())}&to={quote((start + timedelta(days=60)).isoformat())}&limit=100"
    return (await c.api.get(q + ("&include_cancelled=true" if cancelled else "")))["items"]
