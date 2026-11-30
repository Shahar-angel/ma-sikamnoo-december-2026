from enum import StrEnum


class EventType(StrEnum):
    initial_diagnosis = "initial_diagnosis"
    original_agreement = "original_agreement"
    price_documentation = "price_documentation"
    customer_communication = "customer_communication"
    new_finding = "new_finding"
    change = "change"
    approval = "approval"  # written by the database only
    file = "file"
    work_progress = "work_progress"
    completion_summary = "completion_summary"
    correction = "correction"
    system = "system"
    appointment = "appointment"  # written by the database only


class SourceType(StrEnum):
    original = "original"
    ai_extracted = "ai_extracted"
    ai_inference = "ai_inference"
    professional_confirmed = "professional_confirmed"
    customer_approved = "customer_approved"  # written by the database only


class Visibility(StrEnum):
    customer = "customer"
    internal = "internal"


class Status(StrEnum):
    draft = "draft"
    pending = "pending"
    approved = "approved"
    rejected = "rejected"
    revoked = "revoked"
    superseded = "superseded"
    pre_approved = "pre_approved"
    cancelled = "cancelled"


class Kind(StrEnum):
    """Decision targets; the value is the portal's `type`."""
    agreement = "agreement"
    change_request = "change_request"
    permission = "permission"


class Decision(StrEnum):
    approved = "approved"
    rejected = "rejected"


PROFESSIONAL_EVENT_TYPES = frozenset(EventType) - {EventType.approval, EventType.appointment}
PROFESSIONAL_SOURCE_TYPES = frozenset(SourceType) - {SourceType.customer_approved}


class AppointmentKind(StrEnum):
    diagnosis = "diagnosis"
    work = "work"


class AppointmentStatus(StrEnum):
    proposed = "proposed"
    confirmed = "confirmed"
    declined = "declined"
    change_requested = "change_requested"
    cancelled = "cancelled"
