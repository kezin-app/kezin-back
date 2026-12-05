from enum import StrEnum


class RequestType(StrEnum):
    APPEAL = "appeal"
    JOIN_REQUEST = "join_request"
    EXPORT = "export"
    REPORT = "report"
    MODERATION_DECISION = "moderation_decision"


class RequestStatus(StrEnum):
    UNDER_REVIEW = "under_review"
    APPROVED = "approved"
    REJECTED = "rejected"
    CANCELLED = "cancelled"
    DONE = "done"


class StatusDetail(StrEnum):
    """Type-specific state (requests.md §3)."""

    PENDING = "pending"
    APPROVED = "approved"
    APPROVED_WAITLISTED = "approved_waitlisted"
    DECLINED = "declined"
    EXPIRED = "expired"
    CANCELLED = "cancelled"
    UNDER_REVIEW = "under_review"
    UPHELD = "upheld"
    REJECTED = "rejected"
    RESOLVED = "resolved"
    RECEIVED = "received"
    IN_REVIEW = "in_review"
    ANSWERED = "answered"
    CLOSED = "closed"
    PREPARING = "preparing"
    READY = "ready"
    APPLIED = "applied"
    APPEALED = "appealed"
    LIFTED = "lifted"


class SubjectKind(StrEnum):
    EVENT = "event"
    ACCOUNT = "account"
    CASE = "case"


class ReplyOutcome(StrEnum):
    ACTION_TAKEN = "action_taken"
    NO_VIOLATION_FOUND = "no_violation_found"
