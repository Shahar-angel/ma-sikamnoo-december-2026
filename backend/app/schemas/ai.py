"""AI input limits and output schemas. Whatever the engine returns must pass these before it is stored."""
from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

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


class ProposeData(Strict):
    title: Labeled
    description: Labeled
    address: Labeled
    customer_name: Labeled
    customer_phone: Labeled
    amounts_mentioned: list[Amount] = Field(max_length=20)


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


DATA: dict[AiTask, type[Strict]] = {
    AiTask.propose_work_order: ProposeData, AiTask.analyze: AnalyzeData, AiTask.check_permission: PermissionData,
    AiTask.message: DraftData, AiTask.approval_request: DraftData, AiTask.completion_summary: DraftData,
    AiTask.transcribe: TranscribeData}


class Envelope(Strict):
    engine: str = Field(min_length=1, max_length=20)
    confidence: float = Field(ge=0, le=1)
    question: str | None = Field(max_length=500)
    data: dict


class ProposeIn(In):
    text: Block(5000)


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
    prefill: dict | None = None  # confirm of propose-work-order only: the data for the normal create route
