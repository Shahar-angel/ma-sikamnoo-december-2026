from uuid import UUID

from pydantic import Field

from app.models.records import Decision, Kind
from app.schemas.base import Block, Email, In


class DecisionIn(In):
    type: Kind
    id: UUID
    version: int = Field(ge=1, le=2_000_000_000)
    decision: Decision
    view_hash: str = Field(pattern=r"^[0-9a-f]{64}$")


class AnswerIn(In):
    decision: Decision
    hash: str = Field(pattern=r"^[0-9a-f]{64}$")


class EmailIn(In):
    email: Email


class SyncIn(In):
    jobs: list[UUID] = Field(max_length=100)  # the jobs this phone already holds


class FeedbackIn(In):
    text: Block(1000)
