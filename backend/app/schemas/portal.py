from uuid import UUID

from pydantic import Field

from app.models.records import Decision, Kind
from app.schemas.base import Block, In


class DecisionIn(In):
    type: Kind
    id: UUID
    version: int = Field(ge=1, le=2_000_000_000)
    decision: Decision
    view_hash: str = Field(pattern=r"^[0-9a-f]{64}$")


class QuestionIn(In):
    question: Block(1000)


class FeedbackIn(In):
    text: Block(1000)
