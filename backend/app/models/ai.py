from enum import StrEnum


class AiStatus(StrEnum):
    """ai_tasks.status (database check)."""
    pending = "pending"
    completed = "completed"
    failed = "failed"
    needs_clarification = "needs_clarification"
    confirmed = "confirmed"
    dismissed = "dismissed"


class AiTask(StrEnum):
    """ai_tasks.task_type. The three drafts are named by their kind."""
    propose_work_order = "propose_work_order"
    analyze = "analyze"
    check_permission = "check_permission"
    message = "message"
    approval_request = "approval_request"
    completion_summary = "completion_summary"
    transcribe = "transcribe"
    estimate = "estimate"  # voice (round 5): proposals only
    change = "change"
    reschedule = "reschedule"
    completion = "completion"
    lookup = "lookup"
    visit = "visit"  # P5 round 3: "קבע אבחון לאלדד ביום שלישי בעשר"; task_type is free text in ai_tasks, so no migration
    profile = "profile"  # voice (P5 round 2): "קוראים לי ..."; task_type is free text in ai_tasks, so no migration
