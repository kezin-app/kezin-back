from datetime import datetime

from app.common.exceptions.base import ApplicationError


class EventNotFoundError(ApplicationError):
    """The event does not exist or the caller may not see it (EVENT_NOT_FOUND)."""

    def __init__(self) -> None:
        super().__init__("EVENT_NOT_FOUND")


class NotEventOrganizerError(ApplicationError):
    """The caller is not the Organizer (NOT_EVENT_ORGANIZER; BRQ-07 AC14)."""

    def __init__(self) -> None:
        super().__init__("NOT_EVENT_ORGANIZER")


class EventAlreadyStartedError(ApplicationError):
    def __init__(self) -> None:
        super().__init__("EVENT_ALREADY_STARTED")


class EventNotInvitableError(ApplicationError):
    """The event is not Published (draft, under review, hidden, cancelled, completed)."""

    def __init__(self) -> None:
        super().__init__("EVENT_NOT_INVITABLE")


class PrivateLinkPublicEventError(ApplicationError):
    def __init__(self) -> None:
        super().__init__("PRIVATE_LINK_PUBLIC_EVENT")


class PrivateLinkNotFoundError(ApplicationError):
    def __init__(self) -> None:
        super().__init__("PRIVATE_LINK_NOT_FOUND")


class PrivateLinkAlreadyActiveError(ApplicationError):
    def __init__(self) -> None:
        super().__init__("PRIVATE_LINK_ALREADY_ACTIVE")


class PrivateLinkExpiryInvalidError(ApplicationError):
    """`expires_at` is not in the future or is not before the event start."""

    def __init__(self) -> None:
        super().__init__("PRIVATE_LINK_EXPIRY_INVALID")


class PrivateLinkMaxUsesBelowUsesError(ApplicationError):
    def __init__(self) -> None:
        super().__init__("PRIVATE_LINK_MAX_USES_BELOW_USES")


class PrivateLinkInvalidError(ApplicationError):
    """Revoked, replaced, expired, exhausted, started or frozen: one answer, no detail."""

    def __init__(self) -> None:
        super().__init__("PRIVATE_LINK_INVALID")


class InvitationCooldownActiveError(ApplicationError):
    def __init__(self, blocked_until: datetime) -> None:
        super().__init__("INVITATION_COOLDOWN_ACTIVE", {"blocked_until": blocked_until})


class InvitationDailyLimitReachedError(ApplicationError):
    def __init__(self, retry_at: datetime) -> None:
        super().__init__("INVITATION_DAILY_LIMIT_REACHED", {"retry_at": retry_at})


class InvitationNotFoundError(ApplicationError):
    def __init__(self) -> None:
        super().__init__("INVITATION_NOT_FOUND")


class InvitationNotActiveError(ApplicationError):
    def __init__(self) -> None:
        super().__init__("INVITATION_NOT_ACTIVE")
