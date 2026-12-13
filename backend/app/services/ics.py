"""Calendar files (RFC 5545), a pure function: no I/O, no secrets. Every value is escaped, so a name or an address can never
add a property or end the event. No amounts, no tokens, no links go in."""
from datetime import datetime, timedelta, timezone
from uuid import UUID

KIND_LABEL = {"diagnosis": "ביקור אבחון", "work": "ביקור לעבודה"}
STATUS = {"confirmed": "CONFIRMED", "cancelled": "CANCELLED"}  # everything else is still waiting for the customer
_DROP = {c: None for c in [*range(0, 32), 0x7F, 0x85, 0x2028, 0x2029]}
_DROP.pop(10)  # newline becomes \n


def ts(value) -> datetime:
    """A PostgREST or fake timestamp (any ISO form) as an aware UTC datetime."""
    d = value if isinstance(value, datetime) else datetime.fromisoformat(str(value))
    if d.tzinfo is None:
        raise ValueError("naive timestamp")
    return d.astimezone(timezone.utc)


def text(value: str) -> str:
    """TEXT value: CR and CRLF count as a newline, other control characters go, then \\ ; , and newline are escaped."""
    s = str(value).replace("\r\n", "\n").replace("\r", "\n").translate(_DROP)
    return s.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def fold(line: str) -> str:
    """Lines of at most 75 octets; a continuation starts with one space. A character is never cut in the middle."""
    out, cur, size = [], "", 0
    for ch in line:
        n = len(ch.encode())
        if size + n > (75 if not out else 74):
            out.append(cur)
            cur, size = "", 0
        cur += ch
        size += n
    out.append(cur)
    return "\r\n ".join(out)


def _z(d: datetime) -> str:
    return f"{d.year:04d}{d:%m%dT%H%M%S}Z"  # not %Y: glibc does not zero-pad years below 1000


def render(a: dict, summary: str, location: str | None) -> str:
    """`a` is an appointments row. `summary` and `location` are plain text, escaped here."""
    start = ts(a["starts_at"])
    props = [
        "BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//ma-sikamnoo//appointments//HE", "CALSCALE:GREGORIAN", "METHOD:PUBLISH",
        "BEGIN:VEVENT", f"UID:appt-{UUID(str(a['id']))}@ma-sikamnoo", f"SEQUENCE:{int(a['version']) - 1}",
        f"DTSTAMP:{_z(ts(a['updated_at']))}", f"DTSTART:{_z(start)}", f"DTEND:{_z(start + timedelta(minutes=int(a['duration_minutes'])))}",
        f"SUMMARY:{text(summary)}",
    ]
    if location:
        props.append(f"LOCATION:{text(location)}")
    props.append(f"STATUS:{STATUS.get(a['status'], 'TENTATIVE')}")
    if a["status"] != "cancelled":
        for trigger in ("-P1D", "-PT3H"):
            props += ["BEGIN:VALARM", "ACTION:DISPLAY", f"DESCRIPTION:{text(KIND_LABEL[a['kind']])}", f"TRIGGER:{trigger}", "END:VALARM"]
    props += ["END:VEVENT", "END:VCALENDAR"]
    return "".join(fold(p) + "\r\n" for p in props)
