from enum import StrEnum


class WorkOrderStatus(StrEnum):
    draft = "draft"
    open = "open"
    awaiting_customer_approval = "awaiting_customer_approval"
    awaiting_action = "awaiting_action"
    in_progress = "in_progress"
    completed = "completed"
    closed = "closed"


S = WorkOrderStatus
_ACTIVE = {S.open, S.awaiting_customer_approval, S.awaiting_action, S.in_progress}

# The single transition table. Nothing leads to completed here: only /complete does, from COMPLETE_FROM.
# Approval status is separate and never changes this. Nothing is automatic.
TRANSITIONS: dict[S, frozenset[S]] = {
    S.draft: frozenset({S.open}),
    **{s: frozenset(_ACTIVE - {s}) for s in _ACTIVE},
    S.completed: frozenset({S.closed}),
    S.closed: frozenset(),
}


def can_transition(old: S, new: S) -> bool:
    return new in TRANSITIONS[old]


# Completion is its own endpoint (it also checks for pending requests); never while the customer is asked to approve.
COMPLETE_FROM = frozenset({S.open, S.awaiting_action, S.in_progress})
