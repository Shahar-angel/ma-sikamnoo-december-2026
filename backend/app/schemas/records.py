from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, Field, StrictBool, field_validator, model_validator

from app.models.records import PROFESSIONAL_EVENT_TYPES, PROFESSIONAL_SOURCE_TYPES, EventType, SourceType, Visibility
from app.schemas.base import Block, In, Line, Money, MoneyOut, MoneyPositive, Patch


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
        if self.source_reference and self.source_reference.lower().startswith("permission "):
            raise ValueError("reserved reference")  # the database reserves it for pre-approval events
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


class AgreementIn(In):
    total_amount: Money
    currency: str = Field("ILS", pattern=r"^[A-Z]{3}$")
    terms: Block(5000)


class AgreementOut(BaseModel):
    id: UUID
    total_amount: MoneyOut
    currency: str
    terms: str
    version: int
    status: str
    created_at: datetime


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


class ChangeIn(In):
    description: Block(2000)
    additional_amount: Money = Decimal("0.00")
    additional_time: Line(100) | None = None


class ChangePatch(Patch):
    nullable = frozenset({"additional_time"})
    description: Block(2000) | None = None
    additional_amount: Money | None = None
    additional_time: Line(100) | None = None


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
