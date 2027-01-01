"""Which job, visit or addition was meant. When more than one fits the action, the professional's words pick it ("השני", "של יום ראשון",
"בעשר", "האבחון", words of the title); otherwise the server asks, listing them. Never silently the first one."""
from datetime import datetime

from app.agents import hebrew as H
from app.services.agent import catalogue as C
from app.services.agent.spoken import _date_evidence, day_he, variants

VISIT = ("cancel_visit", "move_visit", "send_visit", "set_reminders")
# action -> (table, statuses): it acts on a record inside the job
RECORDS = {"cancel_change": ("changes", ("draft", "pending")), "apply_permission": ("changes", ("draft", "pending")),
           "revoke_permission": ("permissions", ("draft", "pending", "approved")), "withdraw_estimate": ("agreements", ("pending",))}
STATUS = {"close_job": ("completed",), "start_work": ("open", "awaiting_action", "awaiting_customer_approval"),
          "finish_job": ("open", "awaiting_action", "awaiting_customer_approval", "in_progress")}
# said once, with the next step, when the customer has nothing this action could act on
NOTHING = {**dict.fromkeys(VISIT, "אין ביקור לשנות או לבטל"), "cancel_change": "אין תוספת פתוחה", "apply_permission": "אין תוספת ורשות שמתאימות",
           "revoke_permission": "אין רשות פעילה", "withdraw_estimate": "אין הצעה שמחכה ללקוח", "close_job": "אפשר לסגור רק עבודה שהסתיימה, ואין כזו",
           "start_work": "אין עבודה שמחכה להתחלה"}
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
        else:
            out.append(t)
            i += 1
    return out


def narrow(c, action: str, found: list[dict]) -> list[dict]:
    """Keep what the latest words point at. Each clue only narrows; a clue that fits nothing is ignored."""
    said = c.said.turns[-1] if c.said.turns else ""
    toks = H.tokens(said)
    if action == "move_visit":
        toks = _identifying(toks)
    local_now = H.to_local(c.now)
    words = {v for t in toks for v in variants(t)}

    def keep(items, test):
        hit = [x for x in items if test(x)]
        return hit or items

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
    # words that only one of them has: its title, or what the addition or permission is about
    described = [{v for t in H.tokens(f"{x['title']} {x.get('text', '')}") if len(t) > 2 for v in variants(t)} for x in found]
    shared = set.intersection(*described) if len(described) > 1 else set()
    hit = [x for x, d in zip(found, described) if (d - shared) & words]
    return hit or found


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
