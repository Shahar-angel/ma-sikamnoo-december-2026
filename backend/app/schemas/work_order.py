from datetime import datetime
from uuid import UUID

from app.models.work_order import WorkOrderStatus
from app.schemas.base import Block, In, Line, Patch, Stamped


class WorkOrderIn(In):
    customer_id: UUID
    title: Line(200)
    description: Block(5000) | None = None
    address: Line(300) | None = None


class WorkOrderPatch(Patch):
    nullable = frozenset({"description", "address"})
    title: Line(200) | None = None
    description: Block(5000) | None = None
    address: Line(300) | None = None
    status: WorkOrderStatus | None = None


class WorkOrderOut(Stamped):
    customer_id: UUID
    title: str
    description: str | None
    address: str | None
    status: WorkOrderStatus
    opened_at: datetime | None
    completed_at: datetime | None


class WorkOrderRead(WorkOrderOut):
    missing: list[dict] = []  # services/missing.py: what the job still lacks at its stage


class CompletionSummaryIn(In):
    text: Block(5000)
    ai_task_id: UUID | None = None
