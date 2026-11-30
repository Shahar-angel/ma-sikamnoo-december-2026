"""The one interface for SMS and e-mail. Only a simulation exists: a real provider is chosen later and plugs in here.
Nothing in this module may open a network connection."""
import re
import uuid
from dataclasses import dataclass
from typing import Literal, Protocol

Outcome = Literal["sent", "retry", "failed", "unknown"]


@dataclass(frozen=True)
class Result:
    outcome: Outcome
    code: str | None = None  # [a-z0-9_]{1,40}: stored in the queue, so never free text
    provider_id: str | None = None


def sent(provider_id: str) -> Result:
    return Result("sent", None, provider_id)


def retry(code: str) -> Result:
    return Result("retry", code)


def failed(code: str) -> Result:
    return Result("failed", code)


def unknown(code: str) -> Result:
    return Result("unknown", code)


class Sender(Protocol):
    simulated: bool

    async def send(self, channel: str, to: str, text: str) -> Result: ...


def normalize_phone(raw: str | None) -> str | None:
    """An Israeli mobile as E.164 (+9725XXXXXXXX), from 05X-XXXXXXX, spaces, +972, 972 or 00972. Landlines, VoIP and foreign numbers: None."""
    if not isinstance(raw, str):
        return None
    s = re.sub(r"[ \-().]", "", raw)
    if s.startswith("00972"):
        s = "+" + s[2:]
    elif s.startswith("972"):
        s = "+" + s
    elif s.startswith("0"):
        s = "+972" + s[1:]
    return s if re.fullmatch(r"\+9725[0-9]{8}", s) else None


_PART = r"[^@\s<>,;\"'\x00-\x1f\x7f]+"  # no second @, comma, semicolon, quote or control character: exactly one address
_EMAIL = re.compile(_PART + "@" + _PART + r"\." + _PART)  # schemas.base.Email, stricter


class SimulatedSender:
    """Marks every message as simulated and keeps it in memory only (tests read `outbox`). Sends nothing anywhere."""
    simulated = True

    def __init__(self) -> None:
        self.outbox: list[tuple[str, str, str]] = []

    async def send(self, channel: str, to: str, text: str) -> Result:
        if channel == "sms":
            phone = normalize_phone(to)
            if phone is None:
                return failed("invalid_phone")
            to = phone
        elif channel == "email":
            if len(to) > 254 or not _EMAIL.fullmatch(to):
                return failed("invalid_email")
        else:
            return failed("invalid_channel")
        self.outbox.append((channel, to, text))
        return sent("sim-" + uuid.uuid4().hex[:16])


def get_sender(name: str) -> Sender:
    if name == "simulated":
        return SimulatedSender()
    # gate: a real sender may be added here only with ALL of: an allowlist of test destinations, per-owner and per-destination caps,
    # a verified phone number, opt-out handling and legal sign-off (spam and privacy law).
    raise RuntimeError("MESSAGING is not available until a provider is chosen (only 'simulated')")  # the setting's name only
