from datetime import datetime, timedelta, timezone
from enum import StrEnum
from uuid import UUID

from typing import Annotated

from pydantic import AfterValidator, AwareDatetime, BaseModel, Field, StrictBool, model_validator

from app.core.errors import AppError
from app.models.records import AppointmentKind
from app.schemas.base import Email, Block, In, MoneyOutOpt, MoneyPositive

MAX_AHEAD = timedelta(days=730)  # the database allows 2 years; this is never looser


def check_future(value: datetime) -> None:
    """422 for a time that is not in the future or is more than 2 years away. The database checks it again."""
    now = datetime.now(timezone.utc)
    try:
        ok = now < value <= now + MAX_AHEAD
    except OverflowError:  # an extreme year or offset cannot even be compared
        ok = False
    if not ok:
        raise AppError(422, "invalid_time", "המועד חייב להיות בעתיד, עד שנתיים קדימה")


def _whole_minute(v: datetime) -> datetime:
    if v.second or v.microsecond:
        raise ValueError("whole minutes only")  # the text shown and the stored value must match
    return v


Minute = Annotated[AwareDatetime, AfterValidator(_whole_minute)]


class AppointmentIn(In):
    kind: AppointmentKind
    starts_at: Minute
    duration_minutes: int = Field(60, ge=15, le=720)
    note: Block(300) | None = None
    net_amount: MoneyPositive | None = None  # a visit fee, diagnosis only; VAT and the total are the database's
    add_vat: StrictBool = False

    @model_validator(mode="after")
    def _fee(self):
        if self.add_vat and self.net_amount is None:
            raise ValueError("VAT needs an amount")
        if self.kind != AppointmentKind.diagnosis and self.net_amount is not None:
            raise ValueError("only a diagnosis visit can have a fee")
        return self


class Reschedule(In):
    version: int = Field(ge=1, le=2_000_000_000)
    starts_at: Minute


class CancelIn(In):
    version: int = Field(ge=1, le=2_000_000_000)


class AppointmentOut(BaseModel):
    id: UUID
    work_order_id: UUID
    kind: str
    starts_at: datetime
    duration_minutes: int
    location: str | None
    note: str | None
    net_amount: MoneyOutOpt
    add_vat: bool
    vat_rate: MoneyOutOpt
    fee_total: MoneyOutOpt
    status: str
    version: int
    confirmed_starts_at: datetime | None
    requested_starts_at: datetime | None
    response_note: str | None
    last_actor: str
    created_at: datetime
    updated_at: datetime
    needs_customer_approval: bool = False  # proposed: the customer has to approve this version


class MyAppointmentOut(AppointmentOut):
    work_order_title: str | None = None
    customer_id: UUID | None = None  # the card's link on the home page
    customer_name: str | None = None
    customer_phone: str | None = None
    estimate: str | None = None  # the job's estimate as a slot shows it: approved / pending / rejected / after_diagnosis / None


class Response(StrEnum):
    confirm = "confirm"
    decline = "decline"
    other_time = "other_time"


class ResponseIn(In):
    version: int = Field(ge=1, le=2_000_000_000)
    view_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    response: Response
    requested_starts_at: Minute | None = None
    note: Block(500) | None = None
    email: Email | None = None  # optional, with "confirm" only: where the customer wants the appointment sent

    @model_validator(mode="after")
    def _rules(self):
        if self.email is not None and self.response != Response.confirm:
            raise ValueError("an e-mail address comes with an approval only")
        if self.response == Response.other_time:
            if self.requested_starts_at is None and self.note is None:
                raise ValueError("another time needs a time or a note")
        elif self.requested_starts_at is not None:
            raise ValueError("a time can be requested only with other_time")
        return self
