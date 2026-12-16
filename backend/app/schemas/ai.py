"""AI input limits and output schemas. Whatever the engine returns must pass these before it is stored."""
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

from app.models.ai import AiTask
from app.schemas.base import Block, In

Source = Literal["original", "ai_extracted", "ai_inference"]  # where each piece came from


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Labeled(Strict):
    value: str | None = Field(max_length=5000)
    source: Source


class Fact(Strict):
    text: str = Field(max_length=500)
    source: Source


class Amount(Strict):  # only what the input literally contains
    value: str = Field(pattern=r"^[0-9]{1,10}\.[0-9]{2}$")
    quote: str = Field(max_length=60)
    source: Literal["original"]


Money2 = Annotated[str, StringConstraints(pattern=r"^[0-9]{1,10}\.[0-9]{2}$")]


class Diagnosis(Strict):  # shaped like the body of POST /work-orders/{id}/appointments
    kind: Literal["diagnosis"] = "diagnosis"
    starts_at: str = Field(pattern=r"^20[0-9]{2}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:00Z$")
    local: str = Field(max_length=16)  # the same moment on an Israeli wall clock, to say back to the professional
    net_amount: Money2 | None
    add_vat: bool
    add_vat_source: Source
    source: Source


class Work(Strict):  # the work visit said at opening: shaped like the body of POST /work-orders/{id}/appointments (no fee: the price is the draft estimate)
    kind: Literal["work"] = "work"
    starts_at: str = Field(pattern=r"^20[0-9]{2}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:00Z$")
    local: str = Field(max_length=16)
    source: Source


class Match(Strict):  # one of the professional's own customers; a suggestion, never chosen for them
    id: UUID
    full_name: str = Field(max_length=120)
    address: str = Field(max_length=300)
    source: Literal["ai_inference"] = "ai_inference"


class VItem(Strict):  # an estimate or change line, shaped like items on agreements and changes
    kind: Literal["part", "labor", "other"]
    description: str = Field(min_length=1, max_length=200)
    amount: Money2 | None  # null = not known yet (estimates only)
    source: Source = "ai_extracted"


class ProposeData(Strict):
    title: Labeled
    description: Labeled
    address: Labeled
    customer_name: Labeled
    customer_phone: Labeled
    amounts_mentioned: list[Amount] = Field(max_length=20)
    diagnosis: Diagnosis | None = None
    work: Work | None = None
    visit_kind: Literal["diagnosis", "work"] | None = None  # the kind that was asked for when NO time was said (diagnosis/work stay None then)
    items: list[VItem] = Field(default=[], max_length=50)  # said with an amount: parts and labour of the DRAFT estimate (never shown to the customer here)
    add_vat: bool = False
    add_vat_source: Source = "ai_inference"
    customer_matches: list[Match] = Field(default=[], max_length=3)
    question: str | None = Field(default=None, max_length=300)
    internal_note: str | None = Field(default=None, max_length=500)  # a reminder for the professional only: saved as an internal event, never shown to the customer
    unsure_note: str | None = Field(default=None, max_length=200)  # "לא הייתי בטוח: ..." one line on the card
    engine: Literal["ai", "rules"] | None = None  # which engine understood the text (the card says so)
    ai_fallback: bool = False  # the smart understanding was unavailable: the rule parser answered (the screen says so)


class AnalyzeData(Strict):
    extracted: list[Fact] = Field(max_length=50)
    missing: list[Fact] = Field(max_length=50)
    contradictions: list[Fact] = Field(max_length=50)
    additional_work: list[Fact] = Field(max_length=50)


class PermissionData(Strict):
    suggestion: Literal["within_scope", "outside_scope", "unclear"]
    permission_id: UUID | None
    reasons: list[Fact] = Field(max_length=10)
    disclaimer: str = Field(max_length=200)


class DraftData(Strict):
    kind: Literal["message", "approval_request", "completion_summary"]
    text: str = Field(min_length=1, max_length=5000)
    source: Source


class TranscribeData(Strict):
    text: str | None = Field(max_length=5000)
    source: Source


class When(Strict):
    mode: Literal["now", "datetime"]
    starts_at: str | None = Field(default=None, pattern=r"^20[0-9]{2}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:00Z$")
    local: str | None = Field(default=None, max_length=16)


class EstimateData(Strict):
    items: list[VItem] = Field(min_length=1, max_length=50)
    add_vat: bool
    add_vat_source: Source
    overrun_cap: Money2 | None
    finding: Labeled | None = None
    when: When | None = None
    question: str | None = Field(default=None, max_length=300)
    source: Source = "ai_extracted"


class ChangeData(Strict):
    description: str = Field(min_length=1, max_length=2000)
    net_amount: Money2 | None
    items: list[VItem] | None = Field(default=None, min_length=1, max_length=50)
    add_vat: bool
    add_vat_source: Source
    vat_rate: Money2
    gross_total: Money2
    overrun_remaining: Money2 | None
    permission_id: UUID | None = None
    suggestion: Literal["within_overrun", "needs_approval"]
    reasons: list[Fact] = Field(max_length=5)
    disclaimer: str = Field(max_length=200)
    source: Source = "ai_extracted"


class RescheduleData(Strict):
    starts_at: str = Field(pattern=r"^20[0-9]{2}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:00Z$")
    local: str = Field(max_length=16)
    appointment_id: UUID
    delay_minutes: int | None = Field(default=None, ge=1, le=720)
    version: int = Field(ge=1)
    expected: Literal["stays_confirmed", "needs_customer_approval"]
    reasons: list[Fact] = Field(max_length=5)
    disclaimer: str = Field(max_length=200)
    source: Source = "ai_extracted"


class CompletionData(Strict):
    lines: list[str] = Field(min_length=1, max_length=2)
    text: str = Field(min_length=1, max_length=5000)
    source: Source


class LookupData(Strict):
    query: str = Field(min_length=1, max_length=60)
    candidates: list[Match] = Field(default=[], max_length=5)
    question: str | None = Field(default=None, max_length=300)
    source: Source = "ai_extracted"
    intent: Literal["status", "history", "period_sum", "last_job"] = "status"
    period: dict[str, str] | None = None  # {"from", "to"}: UTC instants, "to" exclusive

    @field_validator("period")
    @classmethod
    def _period(cls, v):
        if v is not None and (set(v) != {"from", "to"} or not datetime.fromisoformat(v["from"].replace("Z", "+00:00")) < datetime.fromisoformat(v["to"].replace("Z", "+00:00"))):
            raise ValueError("period")
        return v


class ProfileData(Strict):
    """What was said about the professional. A field that was not said is null: the prefill carries only the said ones."""
    full_name: Labeled
    business_name: Labeled
    phone: Labeled
    diagnosis_enabled: bool | None = None  # "אני לא עושה ביקורי אבחון": null = not said
    question: str | None = Field(default=None, max_length=300)


class VisitData(Strict):
    """A visit to set later: which customer (a choice among the professional's own), which kind, when."""
    query: str = Field(min_length=1, max_length=60)
    kind: Literal["diagnosis", "work"]
    starts_at: str = Field(pattern=r"^20[0-9]{2}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:00Z$")
    local: str = Field(max_length=16)
    candidates: list[Match] = Field(default=[], max_length=5)
    question: str | None = Field(default=None, max_length=300)
    source: Source = "ai_extracted"


DATA: dict[AiTask, type[Strict]] = {
    AiTask.propose_work_order: ProposeData, AiTask.analyze: AnalyzeData, AiTask.check_permission: PermissionData,
    AiTask.message: DraftData, AiTask.approval_request: DraftData, AiTask.completion_summary: DraftData,
    AiTask.transcribe: TranscribeData, AiTask.estimate: EstimateData, AiTask.change: ChangeData, AiTask.reschedule: RescheduleData,
    AiTask.completion: CompletionData, AiTask.lookup: LookupData, AiTask.profile: ProfileData, AiTask.visit: VisitData}


class Envelope(Strict):
    engine: str = Field(min_length=1, max_length=20)
    confidence: float = Field(ge=0, le=1)
    question: str | None = Field(max_length=500)
    data: dict


class ProposeIn(In):
    text: Block(3000)


class VoiceIn(In):
    text: Block(3000)


class PrevItem(In):
    kind: Literal["part", "labor", "other"]
    description: str = Field(min_length=1, max_length=200)
    amount: str | None = Field(default=None, max_length=20)


class ItemsVoiceIn(In):  # an estimate or an addition said or typed; `previous` = the rows on the sheet when this is a correction of them
    text: Block(2000)
    previous: list[PrevItem] | None = Field(default=None, max_length=50)


class FieldTextIn(In):  # one re-recorded field: words become digits (phone, amount) with the same helpers the agent uses
    kind: Literal["phone", "amount", "text", "datetime", "email", "profile", "person"]  # profile / person: a whole group said in one breath (name, business, phone)
    text: Block(300)


class FieldTextOut(BaseModel):
    value: str
    date: str | None = None  # datetime kind only: local YYYY-MM-DD / HH:MM, None for a part not understood
    time: str | None = None
    fields: dict[str, str] | None = None  # profile / person kinds: only the parts that were said


class ConfirmIn(In):
    customer_id: UUID | None = None  # lookup: which of the proposed customers


class CheckPermissionIn(In):
    change_id: UUID
    permission_id: UUID | None = None


class DraftIn(In):
    kind: Literal["message", "approval_request", "completion_summary"]
    notes: Block(2000) | None = None


class TaskOut(BaseModel):
    id: UUID
    task_type: str
    work_order_id: UUID | None
    status: str
    confidence: float | None
    result: dict | None
    created_at: datetime
    prefill: dict | None = None  # confirm: the request body for the normal route; nothing is created here
