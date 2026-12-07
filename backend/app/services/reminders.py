"""Sending the queue (round 3). The database decides what is due and hands out each row once (claim_reminders); this module
builds the text at send time, sends it through the one Sender interface and records the result (finish_reminder).
A destination and a text exist only inside this loop: never stored, never logged. Logs carry ids, counters and codes.
Rule that matters most: once a send was attempted, it is never repeated unless the sender said so explicitly (retry)."""
import logging
import re
import unicodedata
from collections import Counter
from datetime import date, datetime, time, timedelta, timezone

from app.core.errors import AppError
from app.services import messaging
from app.services.wrap import opening

log = logging.getLogger("app")

BATCH = 50
MAX_BATCHES = 20  # one run sends at most 1000; the schedule runs again
SMS_MAX = 300
_KIND = {"diagnosis": "פגישת אבחון", "work": "פגישת עבודה"}
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f  <>]+")


_PHONE = re.compile(r"\+?[0-9][0-9 ()\-]{5,29}")  # printed only when it looks like a phone (ASCII digits)
_TLD = r"(?:com|co|il|net|org|io|me|ly|info|biz|gov|edu|app|dev|xyz|top|click|link)"
PREFIX = "מה סיכמנו: "  # fixed start: a business name cannot open the message or pose as its sender


def clean(value, limit: int = 60) -> str:
    """A name inside a text: no control or format characters (bidi, zero-width, soft hyphen), newlines or angle brackets, one line,
    bounded, and nothing a phone would turn into a link: slashes, dots inside a word, dots before a domain ending ("a.com", "דוד.co.il")."""
    s = "".join(" " if unicodedata.category(c) == "Cf" else c for c in _CONTROL.sub(" ", str(value or "")))
    s = re.sub(r"[/\\]", " ", s)
    s = re.sub(r"(?<=[A-Za-z0-9])\.(?=[A-Za-z0-9])", " ", s)
    s = re.sub(r"\.(?=" + _TLD + r"\b)", " ", s, flags=re.I)
    return re.sub(r"\s+", " ", s).strip()[:limit]


def local_text(value: datetime) -> str:
    """DD.MM.YYYY HH:MM in Israel, as the database prints it. shortcut: the clock-change rule (Friday before the last Sunday of
    March 02:00 to the last Sunday of October 02:00) instead of tz data, which this host does not ship; revisit if the law changes."""
    d = value.astimezone(timezone.utc)
    last_sunday = lambda m: date(d.year, m, 31) - timedelta(days=(date(d.year, m, 31).weekday() + 1) % 7)
    start = datetime.combine(last_sunday(3) - timedelta(days=2), time(0, 0), timezone.utc)
    end = datetime.combine(last_sunday(10), time(0, 0), timezone.utc) - timedelta(hours=1)
    return (d + timedelta(hours=3 if start <= d < end else 2)).strftime("%d.%m.%Y %H:%M")


def when(local_starts_at: str) -> str:
    date, _, hhmm = local_starts_at.partition(" ")
    return f"{date} בשעה {hhmm}"


def build_text(row: dict) -> str:
    """Plain Hebrew text. Business name, kind, local date and time, the professional's phone (customer) or the customer's name
    (professional). No relative words, address, amounts, link, note or token."""
    kind = _KIND.get(row["appointment_kind"], "פגישה")
    at = when(row["local_starts_at"])
    biz, cust = clean(row.get("business_name")), clean(row.get("customer_name"))
    raw = str(row.get("professional_phone") or "").strip()
    phone = raw if _PHONE.fullmatch(raw) else ""  # anything else is left out
    k = row["kind"]
    if row["audience"] == "customer":
        if k in ("day_before", "hours_before"):
            text = f"תזכורת: {kind} ב-{at}."
        elif k == "changed" and row["appointment_status"] == "confirmed":
            text = f"המועד של {kind} עודכן ל-{at}. אין צורך באישור נוסף."
        elif k == "changed":
            text = f"מועד {kind} עודכן ל-{at}. אם הפגישה עדיין ממתינה לאישור, אשרו אותה בקישור שכבר קיבלתם."
        elif k == "cancelled":
            text = f"{kind} שנקבעה ל-{at} בוטלה."
        else:
            raise ValueError("kind")
        # the professional's name and phone wrap every customer message; the DB row carries only the business (its name when there is none)
        text = opening(cust or "לקוח", clean(row.get("professional_name")) or biz, biz if row.get("professional_name") else "") + " " + text
        tail = f"\nטלפון: {phone}" if phone else ""
        return (PREFIX + text)[:SMS_MAX - len(tail)] + tail
    else:
        who = cust or "הלקוח"
        if k in ("day_before", "hours_before"):
            text = f"תזכורת: {kind} עם {who} ב-{at}."
        elif k == "response":
            verb = {"confirmed": f"אישר את {kind} ל-{at}", "declined": f"דחה את {kind} שנקבעה ל-{at}",
                    "change_requested": f"ביקש מועד אחר ל{kind} שנקבעה ל-{at}"}.get(row["appointment_status"])
            if verb is None:
                raise ValueError("status")
            text = f"{who} {verb}."
        else:
            raise ValueError("kind")
    return (PREFIX + text)[:SMS_MAX]


async def _send(sender, row: dict) -> messaging.Result:
    try:
        text = build_text(row)
    except (KeyError, ValueError):
        return messaging.failed("bad_data")  # nothing was sent
    try:
        res = await sender.send(row["channel"], row["destination"], text)
        if not isinstance(res, messaging.Result):
            raise TypeError
        return res
    except Exception:  # the send may have happened: never repeat it on a guess
        return messaging.unknown("sender_error")


async def run_once(factory, sender, limit: int = BATCH) -> Counter:
    """claim -> send -> finish, in batches until the queue has nothing due. Returns counters only."""
    sv = factory.service()
    n: Counter = Counter()
    simulated = bool(getattr(sender, "simulated", False))
    empty = 0
    for _ in range(MAX_BATCHES):
        rows = await sv.rpc_rows("claim_reminders", {"p_limit": limit})
        empty = 0 if rows else empty + 1  # rows skipped inside the database are not returned: stop only after two empty batches
        for row in rows:
            n["claimed"] += 1
            res = await _send(sender, row)
            n[res.outcome] += 1
            log.info("reminder %s %s %s", row.get("id"), res.outcome, res.code or "-")
            try:
                recorded = await sv.rpc("finish_reminder", {"p_id": row["id"], "p_result": res.outcome, "p_code": res.code,
                                                            "p_provider_id": res.provider_id, "p_simulated": simulated})
            except AppError:
                recorded = False
            if not recorded:
                n["finish_errors"] += 1  # the row stays 'sending' and becomes 'unknown' after 10 minutes: never resent
                log.error("reminder %s: result not recorded", row.get("id"))
        if empty >= 2:
            break
    return n
