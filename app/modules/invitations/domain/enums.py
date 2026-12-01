from enum import StrEnum


class PrivateLinkStatus(StrEnum):
    ACTIVE = "active"
    REVOKED = "revoked"
    EXPIRED = "expired"
    REPLACED = "replaced"


class ExpiredReason(StrEnum):
    EXPIRES_AT = "expires_at"
    MAX_USES = "max_uses"
    EVENT_STARTED = "event_started"
    EVENT_CANCELLED = "event_cancelled"


class InvitationStatus(StrEnum):
    SENT = "sent"
    ACCEPTED = "accepted"
    DECLINED = "declined"
    REPORTED = "reported"


class CooldownStatus(StrEnum):
    ACTIVE = "active"
    ENDED = "ended"


class CooldownSource(StrEnum):
    AUTOMATED = "automated"
    MODERATOR = "moderator"
