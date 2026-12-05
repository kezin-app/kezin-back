from enum import StrEnum


class ParticipationStatus(StrEnum):
    """Common `ParticipationStatus` (`components/common.yaml`); the waitlist is a separate table
    and reports `relation = waitlisted` (Q-PARTICIPATIONS-8)."""

    GOING = "going"
    PENDING = "pending"
    DECLINED = "declined"
    EXPIRED = "expired"
    CANCELLED = "cancelled"
    LEFT = "left"


class JoinPath(StrEnum):
    OPEN = "open"
    APPROVAL = "approval"
    SCANNER = "scanner"
    WAITLIST_PROMOTION = "waitlist_promotion"
    ORGANIZER_PROMOTION = "organizer_promotion"


class Decision(StrEnum):
    APPROVED = "approved"
    DECLINED = "declined"


class ExpiryReason(StrEnum):
    EVENT_STARTED = "event_started"
    EVENT_CANCELLED = "event_cancelled"


class EndReason(StrEnum):
    SELF = "self"
    RELEASED = "released"
    REMOVED_BY_MODERATION = "removed_by_moderation"
    BLOCKED = "blocked"
    ACCOUNT_CLOSED = "account_closed"


class WaitlistStatus(StrEnum):
    WAITING = "waiting"
    PROMOTED = "promoted"
    LEFT = "left"
    CLOSED = "closed"


class ConfirmationStatus(StrEnum):
    CONFIRMED = "confirmed"
    RESET = "reset"


class ConfirmationSource(StrEnum):
    USER = "user"
    SCANNER = "scanner"


class OverrideAction(StrEnum):
    APPROVED_RESTRICTED_REQUEST = "approved_restricted_request"
    PROMOTED_OUT_OF_ORDER = "promoted_out_of_order"


class RestrictionStatus(StrEnum):
    ACTIVE = "active"
    LIFTED = "lifted"


class RestrictionSource(StrEnum):
    AUTOMATED = "automated"
    MODERATOR = "moderator"


class LiftReason(StrEnum):
    """Common `LiftReason` (`components/common.yaml`)."""

    APPEAL_UPHELD = "appeal_upheld"
    MODERATOR_LIFTED = "moderator_lifted"
    METRIC_RECOVERED = "metric_recovered"
    EXPIRED = "expired"


class AdminParticipationKind(StrEnum):
    """The row kind of `admin_participations_list_participations` (participations.admin.yaml)."""

    PARTICIPATION = "participation"
    WAITLIST_ENTRY = "waitlist_entry"
