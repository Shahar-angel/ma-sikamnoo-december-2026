from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, Field, StrictBool, field_validator, model_validator

from app.models.records import PROFESSIONAL_EVENT_TYPES, PROFESSIONAL_SOURCE_TYPES, EventType, SourceType, Visibility
from app.schemas.base import _MAX_MONEY, Block, In, Line, Money, MoneyOut, MoneyOutOpt, MoneyPositive, Patch


class EventIn(In):
    event_type: EventType
    description: Block(5000)
    source_type: SourceType
    source_reference: Line(200) | None = None
    visibility: Visibility = Visibility.customer
    corrects_event_id: UUID | None = None

    @model_validator(mode="after")
    def _rules(self):
        if self.event_type not in PROFESSIONAL_EVENT_TYPES or self.source_type not in PROFESSIONAL_SOURCE_TYPES:
            raise ValueError("type not allowed")
        if (self.event_type == EventType.correction) != (self.corrects_event_id is not None):
            raise ValueError("correction needs corrects_event_id, and only it")
        if self.visibility == Visibility.internal and self.event_type != EventType.system:
            raise ValueError("only system events may be internal")
        if self.source_reference and self.source_reference.lower().startswith(("permission ", "appointment ")):
            raise ValueError("reserved reference")  # the database reserves them for pre-approval and appointment events
        return self


class EventOut(BaseModel):
    id: UUID
    event_type: str
    description: str
    source_type: str
    source_reference: str | None
    visibility: str
    created_by: UUID | None
    corrects_event_id: UUID | None
    created_at: datetime


class Submit(In):
    version: int = Field(ge=1, le=2_000_000_000)


class Item(In):
    kind: Literal["part", "labor", "other"]
    description: Line(200)
    amount: Money | None  # required; null = "not known yet" (agreements marked as an estimate only)


Items = Annotated[list[Item], Field(min_length=1, max_length=50)]


class ItemOut(BaseModel):
    kind: str
    description: str
    amount: MoneyOutOpt


def _check_items(items: list[Item] | None, estimate: bool) -> None:
    """Only shape and range; VAT, subtotal and totals are calculated by the database."""
    if items is None:
        return
    if not estimate and any(i.amount is None for i in items):
        raise ValueError("unknown amount outside an estimate")
    if sum((i.amount for i in items if i.amount is not None), Decimal(0)) > _MAX_MONEY:
        raise ValueError("total too large")


class AgreementIn(In):
    """Exactly one of total_amount (legacy: one final sum, no VAT), net_amount or items."""
    total_amount: Money | None = None
    net_amount: Money | None = None
    items: Items | None = None
    add_vat: StrictBool = False
    is_estimate: StrictBool = False
    overrun_cap: MoneyPositive | None = None
    currency: str = Field("ILS", pattern=r"^[A-Z]{3}$")
    terms: Block(5000)

    @model_validator(mode="after")
    def _money_rules(self):
        if sum(x is not None for x in (self.total_amount, self.net_amount, self.items)) != 1:
            raise ValueError("exactly one of total_amount, net_amount, items")
        if self.add_vat and self.total_amount is not None:
            raise ValueError("VAT only with net_amount or items")
        if self.overrun_cap is not None and self.currency != "ILS":
            raise ValueError("overrun cap is in ILS")
        _check_items(self.items, self.is_estimate)
        return self


class AgreementOut(BaseModel):
    id: UUID
    total_amount: MoneyOut
    currency: str
    terms: str
    version: int
    status: str
    created_at: datetime
    items: list[ItemOut] | None = None
    net_amount: MoneyOutOpt = None
    add_vat: bool = False
    vat_rate: MoneyOutOpt = None
    subtotal: MoneyOutOpt = None
    vat_amount: MoneyOutOpt = None
    is_estimate: bool = False
    has_unknown: bool = False
    overrun_cap: MoneyOutOpt = None


class PermissionIn(In):
    maximum_amount: MoneyPositive
    permitted_scope: Block(2000)
    conditions: Block(2000) | None = None
    valid_until: AwareDatetime | None = None


class PermissionOut(BaseModel):
    id: UUID
    maximum_amount: MoneyOut
    permitted_scope: str
    conditions: str | None
    valid_until: datetime | None
    approved_at: datetime | None
    status: str
    version: int
    created_at: datetime
    agreement_id: UUID | None = None


class ChangeIn(In):
    """Exactly one of additional_amount (legacy: one final sum, no VAT; 0.00 when nothing is given), net_amount or items."""
    description: Block(2000)
    additional_amount: Money | None = None
    net_amount: Money | None = None
    items: Items | None = None
    add_vat: StrictBool = False
    additional_time: Line(100) | None = None

    @model_validator(mode="after")
    def _money_rules(self):
        given = sum(x is not None for x in (self.additional_amount, self.net_amount, self.items))
        if given > 1 or (self.add_vat and (given == 0 or self.additional_amount is not None)):
            raise ValueError("one money mode; VAT only with net_amount or items")
        if given == 0:
            self.additional_amount = Decimal("0.00")
        _check_items(self.items, False)
        return self


class ChangePatch(Patch):
    """A patch that switches the money mode names the new one; changes() nulls the others toward the database,
    because the database refuses items together with net_amount (and VAT on a single sum)."""
    nullable = frozenset({"additional_time"})
    description: Block(2000) | None = None
    additional_amount: Money | None = None
    net_amount: Money | None = None
    items: Items | None = None
    add_vat: StrictBool | None = None
    additional_time: Line(100) | None = None

    @model_validator(mode="after")
    def _money_rules(self):
        modes = [k for k in ("additional_amount", "net_amount", "items") if k in self.model_fields_set]
        if len(modes) > 1 or (self.add_vat and modes == ["additional_amount"]):
            raise ValueError("one money mode; VAT only with net_amount or items")
        _check_items(self.items, False)
        return self

    def changes(self) -> dict:
        c = super().changes()
        if "additional_amount" in c:
            c |= {"items": None, "net_amount": None, "add_vat": False}
        elif "net_amount" in c:
            c["items"] = None
        elif "items" in c:
            c["net_amount"] = None
        return c


class ChangeOut(BaseModel):
    id: UUID
    description: str
    additional_amount: MoneyOut
    additional_time: str | None
    status: str
    version: int
    covered_by_permission_id: UUID | None
    created_at: datetime
    updated_at: datetime
    items: list[ItemOut] | None = None
    net_amount: MoneyOutOpt = None
    add_vat: bool = False
    vat_rate: MoneyOutOpt = None
    subtotal: MoneyOutOpt = None
    vat_amount: MoneyOutOpt = None


class UpdateOut(BaseModel):
    id: UUID
    change_request_id: UUID
    created_at: datetime
    seen_at: datetime | None
    question: str | None
    question_at: datetime | None


class ApplyPermission(In):
    permission_id: UUID
    version: int = Field(ge=1, le=2_000_000_000)
    scope_confirmed: StrictBool  # a real JSON true, not 1 or "true"

    @field_validator("scope_confirmed")
    @classmethod
    def _true(cls, v):
        if v is not True:
            raise ValueError("scope must be confirmed")
        return v


class PermissionUse(BaseModel):
    permission_id: UUID
    maximum: MoneyOut
    used: MoneyOut
    remaining: MoneyOut


class SummaryOut(BaseModel):
    agreed_total: MoneyOut
    pending_total: MoneyOut
    permissions: list[PermissionUse]


class AttachmentOut(BaseModel):
    id: UUID
    event_id: UUID | None
    file_name: str
    file_type: str
    created_at: datetime
