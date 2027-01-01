"""The ONE place that decides where a customer's job stands and what the next step is (docs/TESTER_ROUND_2.md §3, §6).
The customers board, the home screen and the agent read it. Pure: rows in, a dict out."""
from datetime import datetime, timedelta

from app.agents.hebrew import IL
from app.services.agent.flow import flow_of, latest_estimate

GROUPS = {"mine": "מחכה לכם", "customer": "מחכה ללקוח", "work": "בעבודה", "done": "הסתיים"}
ACTIONS = {"visit": "קביעת מועד", "estimate": "שליחת הצעת מחיר", "resend": "שליחה שוב", "fix": "תיקון ושליחה שוב",
           "start": "התחלת העבודה", "finish": "סיום העבודה", "new_job": "עבודה חדשה"}
_DAYS = ("שני", "שלישי", "רביעי", "חמישי", "שישי", "שבת", "ראשון")  # date.weekday(): Monday first


def _at(s) -> datetime:
    return datetime.fromisoformat(str(s).replace("Z", "+00:00"))


def _changed(r: dict) -> datetime:
    # shortcut: agreements and permissions keep no "sent at"; they are sent right after they are written
    return _at(r.get("updated_at") or r["created_at"])


def _ago(then: datetime, now: datetime) -> str:
    n = (now.astimezone(IL).date() - then.astimezone(IL).date()).days
    return "היום" if n <= 0 else "אתמול" if n == 1 else "לפני יומיים" if n == 2 else f"לפני {n} ימים"


def _when(at: datetime, now: datetime) -> str:
    d, today = at.astimezone(IL), now.astimezone(IL).date()
    n = (d.date() - today).days
    day = "היום" if n == 0 else "מחר" if n == 1 else f"ביום {_DAYS[d.weekday()]}" if 1 < n < 7 else f"ב-{d.day}.{d.month}"
    return f"{day} ב-{d:%H:%M}"


def _days(then: datetime, now: datetime) -> int:
    return (now.astimezone(IL).date() - then.astimezone(IL).date()).days


# what was forgotten, most important first; the card shows the line and the agent says it
FACTS = ("no_work_time", "no_estimate", "visit_passed", "no_answer")


def _fact(key: str, line: str, since: datetime, now: datetime) -> dict:
    return {"key": key, "line": line, "rank": FACTS.index(key), "days": max(_days(since, now), 0)}


def _forgotten(job: dict, appts: list[dict], ag: dict | None, waiting: list[tuple], events: list[dict], now: datetime) -> dict | None:
    live = [a for a in appts if a["status"] not in ("cancelled", "declined")]
    ended = [a for a in live if a["status"] == "confirmed" and _at(a["starts_at"]) + timedelta(minutes=a.get("duration_minutes") or 0) <= now]
    last = ended[-1] if ended else None
    ahead = any(a["status"] in ("confirmed", "proposed") and _at(a["starts_at"]) > now for a in live)
    if job["status"] != "in_progress" and not ahead:
        if ag and ag["status"] == "approved" and not any(a["kind"] == "work" for a in live):
            since = _changed(ag)
            n = _days(since, now)
            return _fact("no_work_time", f"ההצעה אושרה{f' {_ago(since, now)}' if n >= 2 else ''}, עדיין אין מועד לעבודה", since, now)
        if last and (not ag or ag["status"] == "draft"):
            return _fact("no_estimate", "הביקור הסתיים, עדיין לא נשלחה הצעת מחיר", _at(last["starts_at"]), now)
    if last and not ahead:
        at = _at(last["starts_at"])
        later = [*events, *appts, *([ag] if ag else []), *(r for r, _ in waiting)]
        if not any(_changed(r) > at for r in later if r is not last):
            return _fact("visit_passed", f"הביקור היה {_ago(at, now)}, ולא נרשם כלום אחריו", at, now)
    if waiting or any(a["status"] == "proposed" and _at(a["starts_at"]) > now for a in live):
        r, what = waiting[0] if waiting else (next(a for a in live if a["status"] == "proposed" and _at(a["starts_at"]) > now), "המועד")
        sent = _changed(r)
        n = _days(sent, now)
        if n >= 2:
            since = "יומיים" if n == 2 else f"{n} ימים"
            return _fact("no_answer", f"{what} מחכה לתשובה כבר {since}", sent, now)
    return None


def customer_status(customer_id: str, job: dict | None, appts: list[dict], agreements: list[dict],
                    changes: list[dict], permissions: list[dict], diag: bool, now: datetime, events: list[dict] = ()) -> dict:
    """`job` is the customer's newest job that is not closed (None: there is none). The other lists are that job's rows.
    `rank` then `at` order the cards, most urgent first inside a group."""
    ids = {"customer_id": customer_id, **({"work_order_id": job["id"]} if job else {})}
    fact = None

    def out(group, tone, line, action, rank, at, **more):
        return {"group": group, "tone": tone, "line": line, "fact": fact, "action": {"key": action, "label": ACTIONS[action]},
                "ids": {**ids, **more}, "rank": rank, "at": at.isoformat()}

    if job is None:
        return out("done", "hold", "אין עבודה פתוחה", "new_job", 9, now)
    if job["status"] in ("completed", "closed"):
        end = _at(job.get("completed_at") or job.get("updated_at") or job["created_at"])
        return out("done", "ok", f"העבודה הסתיימה {_ago(end, now)}", "new_job", 8, end)

    appts = sorted(appts, key=lambda a: _at(a["starts_at"]))
    ag = latest_estimate(agreements)
    live = [a for a in appts if a["status"] not in ("cancelled", "declined")]
    proposed = [a for a in live if a["status"] == "proposed"]
    pending = [(c, "התוספת") for c in changes if c["status"] == "pending"] + [
        (p, "בקשת האישור") for p in permissions if p["status"] == "pending" and not (p.get("valid_until") and _at(p["valid_until"]) <= now)]
    working = job["status"] == "in_progress"
    fact = _forgotten(job, appts, ag, ([(ag, "ההצעה")] if ag and ag["status"] == "pending" else []) + pending, list(events), now)

    # 1. the customer said no and nothing newer answers it
    declined = [a for a in appts if a["status"] == "declined" and not any(_changed(b) > _changed(a) for b in live)]
    if not working and (declined or (ag and ag["status"] == "rejected")):
        r = declined[-1] if declined else ag
        more = {"appointment_id": r["id"]} if declined else {"record_id": r["id"]}
        return out("mine", "act", f"לא אישר/ה {_ago(_changed(r), now)}", "fix", 0, _changed(r), **more)
    # 2. a visit that was sent and its time went by, or an old request for another time
    stale = [a for a in proposed if _at(a["starts_at"]) <= now] or [a for a in live if a["status"] == "change_requested"]
    if stale:
        a = stale[0]
        line = "ביקש/ה מועד אחר" if a["status"] == "change_requested" else "המועד עבר ולא אושר"
        return out("mine", "act", line, "visit", 1, _at(a["starts_at"]), appointment_id=a["id"])
    # 3. something is with the customer
    waiting = ([(ag, "ההצעה")] if ag and ag["status"] == "pending" else []) + pending
    if proposed or waiting:
        r, what = waiting[0] if waiting else (proposed[0], "המועד")
        sent = _changed(r)
        verb = "נשלח" if what == "המועד" else "נשלחה"
        more = {"appointment_id": r["id"]} if what == "המועד" else {"record_id": r["id"]}
        return out("customer", "hold", f"{what} {verb} {_ago(sent, now)}, אין תשובה", "resend", 3, sent, **more)
    # 4. approved work and visits
    if working:
        return out("work", "ok", "העבודה בביצוע", "finish", 0, _changed(job))
    flow = flow_of(job["status"], appts, agreements, diag, now)
    confirmed = [a for a in live if a["status"] == "confirmed"]
    ahead = [a for a in confirmed if _at(a["starts_at"]) + timedelta(minutes=a.get("duration_minutes") or 0) > now]
    work_past = [a for a in confirmed if a["kind"] == "work" and a not in ahead]
    if ahead:
        a = ahead[0]
        at = _at(a["starts_at"])
        if a["kind"] == "diagnosis" and flow["key"] != "work":
            return out("work", "ok", f"אבחון {_when(at, now)}, הצעה אחריו" if not ag else f"אבחון {_when(at, now)}",
                       "estimate", 1, at, appointment_id=a["id"])
        return out("work", "ok", f"ביקור {_when(at, now)}", "start", 1, at, appointment_id=a["id"])
    if flow["key"] == "work":
        if work_past:
            a = work_past[-1]
            return out("mine", "act", f"הביקור היה {_ago(_at(a['starts_at']), now)}", "start", 2, _at(a["starts_at"]), appointment_id=a["id"])
        return out("mine", "act", "ההצעה אושרה, אין מועד לעבודה", "visit", 2, _changed(ag) if ag else _at(job["created_at"]))
    if ag and ag["status"] == "draft":
        return out("mine", "act", "ההצעה מוכנה ועוד לא נשלחה", "estimate", 3, _changed(ag), record_id=ag["id"])
    if flow["key"] == "estimate":
        return out("mine", "act", "האבחון הסתיים, אין עדיין הצעה", "estimate", 3, _at(job["created_at"]))
    if flow["diag"]:
        return out("mine", "act", "אין מועד לאבחון", "visit", 4, _at(job["created_at"]))
    return out("mine", "act", "אין עדיין הצעת מחיר", "estimate", 4, _at(job["created_at"]))
