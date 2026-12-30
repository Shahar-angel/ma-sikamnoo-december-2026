"""Sending the queue (round 3). The database decides what is due and hands out each row once (claim_reminders); this module
builds the text at send time, sends it through the one Sender interface and records the result (finish_reminder).
A destination and a text exist only inside this loop: never stored, never logged. Logs carry ids, counters and codes.
Rule that matters most: once a send was attempted, it is never repeated unless the sender said so explicitly (retry)."""
import hashlib
import logging
import re
import unicodedata
from collections import Counter
from datetime import datetime

from app.agents.hebrew import to_local
from app.core.errors import AppError
from app.services import ics, messaging
from app.services.wrap import opening

log = logging.getLogger("app")

BATCH = 50
LIVE_BATCH = 10  # a claimed row waits for the ones before it: fewer at a time, so what was checked at the claim is still true
MAX_ROWS = 1000  # one run; the schedule runs again
SMS_MAX = 300
SMS_ONE = 201  # a Hebrew SMS of up to 201 characters is billed as one
# live sending only (the database counts them): messages per appointment ever, and per destination / professional / everyone per day.
# The last two come from the settings (MESSAGING_OWNER_DAILY_CAP, MESSAGING_GLOBAL_DAILY_CAP).
CAPS = {"p_per_appointment": 20, "p_per_destination": 6, "p_per_owner": 60, "p_global": 300}
_NAMES = ("business_name", "professional_name", "customer_name")
# five digits or more with any run of separators or single letters between them (a number to call), and star codes ("*6050")
_DIGITS = re.compile(r"\d(?:(?:[\W_]|(?<![^\W\d_])[^\W\d_](?![^\W\d_]))*\d){4,}")
_STAR = re.compile("[*\u204e\u2217\u2731] ?\\d+")
_DOTS = re.compile("(?<=\\S)[.\u00b7\u0387\u05c5\u06d4\u0701\u0702\u2022\u2024\u2027\u2219\u22c5\u2e31\u2e33\u3002\u30fb\ua4f8\ufe52\uff0e\uff61\uff65]+(?=\\S)")
_KIND = {"diagnosis": "ביקור אבחון", "work": "ביקור לעבודה"}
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


def live_name(value) -> str:
    """A name inside a message that is really sent: no phone-like numbers and no dot a phone could read as an address. "מוסך 24" stays."""
    s = unicodedata.normalize("NFKC", str(value or ""))  # full-width digits and dots become the ordinary ones
    s = "".join(" " if unicodedata.category(c) == "Cf" else c for c in s)
    return _DOTS.sub(" ", _DIGITS.sub(" ", _STAR.sub(" ", re.sub(r"\s+", " ", s))))


def local_text(value: datetime) -> str:
    """DD.MM.YYYY HH:MM in Israel, as the database prints it (the one zone helper, agents/hebrew.py)."""
    return to_local(value).strftime("%d.%m.%Y %H:%M")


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
            text = f"מועד {kind} עודכן ל-{at}. אם הביקור עדיין ממתין לאישור, אשרו אותו בקישור שכבר קיבלתם."
        elif k == "cancelled":
            text = f"{kind} שנקבע ל-{at} בוטל."
        elif k == "invite":
            text = f"{kind} ב-{at} אושר."
        else:
            raise ValueError("kind")
        # the professional's name and phone wrap every customer message;
        pro = clean(row.get("professional_name"))  # the professional's own name, and the business when it is another name (a professional without a business: the business column holds his name)
        text = opening(cust or "לקוח", pro or biz, biz if pro and biz != pro else "") + " " + text
        tail = f"\nטלפון: {phone}" if phone else ""
        return (PREFIX + text)[:SMS_MAX - len(tail)] + tail
    else:
        who = cust or "הלקוח"
        if k in ("day_before", "hours_before"):
            text = f"תזכורת: {kind} עם {who} ב-{at}."
        elif k == "response":
            verb = {"confirmed": f"אישר את {kind} ל-{at}", "declined": f"דחה את {kind} שנקבע ל-{at}",
                    "change_requested": f"ביקש מועד אחר ל{kind} שנקבע ל-{at}"}.get(row["appointment_status"])
            if verb is None:
                raise ValueError("status")
            text = f"{who} {verb}."
        else:
            raise ValueError("kind")
    return (PREFIX + text)[:SMS_MAX]


def sms_text(row: dict, link: str | None = None) -> str:
    """build_text, fitted with the removal link into one SMS: names are shortened, then dropped, then the phone and the advice.
    The first sentence (what, date, time) and the link are never cut."""
    tail = f"\nלהסרה: {link}" if link else ""
    room = SMS_ONE - len(tail)
    text = build_text(row)
    if len(text) <= room:
        return text + tail
    short = {**row, **{k: clean(row.get(k), 15) for k in ("business_name", "professional_name", "customer_name")}}
    text = build_text(short)
    if len(text) <= room:
        return text + tail
    core = build_text({**row, "business_name": "", "professional_name": "", "customer_name": "", "professional_phone": None})
    # core is the prefix, "שלום <word>," and the sentences: keep the first sentence only
    first = PREFIX + re.split(r"(?<=[0-9])\. ", core.split(", ", 1)[1] if row["audience"] == "customer" else core.removeprefix(PREFIX))[0].rstrip(".") + "."
    biz = clean(row.get("business_name"), 15)
    for extra in (f" ({biz})" if biz else "", ""):
        if len(first + extra) <= room:
            return first + extra + tail
    return first + tail


_SLASH = re.compile(r"(?<=[0-9])/(?=[0-9])")  # a house number "10/3", which clean() would read as part of a link


def calendar_file(row: dict, a: dict) -> str:
    """The .ics of one customer e-mail: the visit's kind, the business, the place and the time. `row` is the claimed row (names already
    cleaned), `a` is reminder_calendar's answer. The UID is the appointment's, SEQUENCE rises with its version."""
    where = _SLASH.sub("\u2044", str(a.get("location") or ""))
    where = clean(live_name(where), 200).replace("\u2044", "/")
    return ics.render({"id": a["appointment_id"], "version": a["version"], "updated_at": a["updated_at"], "starts_at": a["starts_at"],
                       "duration_minutes": a["duration_minutes"], "status": row["appointment_status"], "kind": row["appointment_kind"]},
                      f"{ics.KIND_LABEL[row['appointment_kind']]} - {clean(row.get('business_name'))}", where or None)


async def _deliver(sv, sender, row: dict) -> messaging.Result:
    """The text, then (live only) the gate: channel on, allowed destination, not removed, under the caps. Then the send."""
    live = not getattr(sender, "simulated", False)
    channel, customer = row.get("channel"), row.get("audience") == "customer"
    if live and not customer and channel == "sms":
        # the professional's phone was never verified: no SMS to it (push and e-mail reach them). Phone verification would lift this.
        return messaging.skipped("phone_unverified")
    if live:
        # the professional's phone is free text nobody verified: no phone line in a live message. Phone verification would lift this.
        row = {**row, **{k: live_name(row.get(k)) for k in _NAMES}, "professional_phone": None}
    link = sender.link(row["id"]) if live and customer and hasattr(sender, "link") else None
    try:
        text = sms_text(row, link) if live and channel == "sms" else build_text(row)
    except (KeyError, ValueError):
        return messaging.failed("bad_data")  # nothing was sent
    calendar = {}  # passed to the sender only when there is a file
    if live:
        dest, why = sender.check(channel, row["destination"])
        if why:
            return why
        if customer and channel == "email" and row.get("kind") in ("invite", "changed", "cancelled"):
            try:  # before the gate: a failure here uses up no cap
                found = await sv.rpc_rows("reminder_calendar", {"p_id": row["id"]})
                if found:
                    calendar = {"ics": calendar_file(row, found[0])}
                elif row["kind"] == "invite":
                    return messaging.skipped("stale")
            except AppError:
                return messaging.retry("gate_unavailable")
            except (KeyError, ValueError, TypeError):
                return messaging.failed("bad_data")
        try:
            answer = await sv.rpc_rows("message_gate", {
                "p_id": row["id"], "p_dest_hash": sender.dest_hash(channel, dest),
                "p_token_hash": hashlib.sha256(link.rsplit("#", 1)[1].encode()).hexdigest() if link else None,
                **CAPS, **getattr(sender, "caps", {})})
            code = answer[0]["code"]
        except (AppError, LookupError, TypeError):
            return messaging.retry("gate_unavailable")  # not checked, so not sent
        if code in ("cap_global", "cap_owner"):
            return messaging.Result("defer", code)  # tried again tomorrow while the visit is still ahead
        if code != "ok":
            return messaging.skipped(code)
    try:
        res = await sender.send(channel, row["destination"], text, row["id"], link if channel == "email" else None, **calendar)
        if not isinstance(res, messaging.Result):
            raise TypeError
        return res
    except Exception:  # the send may have happened: never repeat it on a guess
        return messaging.unknown("sender_error")


async def stop_messages(factory, token: str) -> str:
    """The removal link was confirmed: 'done', 'already' or 'unknown'."""
    rows = await factory.service().rpc_rows("unsubscribe", {"p_token_hash": hashlib.sha256(token.encode()).hexdigest()})
    return rows[0]["result"] if rows else "unknown"


async def run_once(factory, sender, limit: int | None = None) -> Counter:
    """claim -> send -> finish, in batches until the queue has nothing due. Returns counters only."""
    sv = factory.service()
    n: Counter = Counter()
    simulated = bool(getattr(sender, "simulated", False))
    empty = 0
    limit = limit or (BATCH if simulated else LIVE_BATCH)
    if not simulated:
        # another key would hash every destination differently, so nobody who opted out would be found: send nothing
        if await sv.rpc("message_key_check", {"p_fingerprint": sender.fingerprint()}) is not True:
            log.error("messaging: MESSAGE_HASH_KEY differs from the one in use; nothing sent")
            n["key_mismatch"] += 1
            return n
        try:
            await sv.rpc("message_housekeeping", {})  # removal tokens older than 90 days
        except AppError:
            log.warning("messaging: old removal tokens not deleted")
    for _ in range(MAX_ROWS // limit):
        rows = await sv.rpc_rows("claim_reminders", {"p_limit": limit})
        empty = 0 if rows else empty + 1  # rows skipped inside the database are not returned: stop only after two empty batches
        for row in rows:
            n["claimed"] += 1
            res = await _deliver(sv, sender, row)
            n[res.outcome] += 1
            log.info("reminder %s %s %s", row.get("id"), res.outcome, res.code or "-")
            if res.code == "cap_global":
                if not n["cap_global"]:
                    log.error("messaging: global daily cap reached")
                n["cap_global"] += 1
            if res.code == "not_claimed":
                continue  # cancelled since the claim (an anonymised customer): there is no result to record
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
