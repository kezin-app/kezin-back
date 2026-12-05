from datetime import datetime

from app.common.exceptions.base import ApplicationError
from app.common.responses.error_response import ErrorOffer


class EventNotFoundError(ApplicationError):
    """The event does not exist, the caller may not see it, or its Organizer blocked the caller
    (EVENT_NOT_FOUND; BRQ-05 A4)."""

    def __init__(self) -> None:
        super().__init__("EVENT_NOT_FOUND")


class JoinRefusedError(ApplicationError):
    """A join refused by the join rules, with the contract code of the first failed rule."""

    def __init__(self, code: str) -> None:
        super().__init__(code)


class AlreadyWaitlistedError(ApplicationError):
    def __init__(self) -> None:
        super().__init__("ALREADY_WAITLISTED")


class PrivateLinkInvalidError(ApplicationError):
    """PRIVATE_LINK_INVALID (410): the redeemed private link can no longer be used to join."""

    def __init__(self) -> None:
        super().__init__("PRIVATE_LINK_INVALID")


class JoinRequestNotFoundError(ApplicationError):
    def __init__(self) -> None:
        super().__init__("JOIN_REQUEST_NOT_FOUND")


class JoinRequestNotPendingError(ApplicationError):
    def __init__(self) -> None:
        super().__init__("JOIN_REQUEST_NOT_PENDING")


class EventFullError(ApplicationError):
    """EVENT_FULL (409): no free seat. On a join the client offers the Waitlist; an Organizer's
    promotion carries no offer."""

    def __init__(self, *, offer_waitlist: bool = True) -> None:
        super().__init__(
            "EVENT_FULL", {"offer": ErrorOffer.JOIN_WAITLIST} if offer_waitlist else None
        )


class EventAlreadyStartedError(ApplicationError):
    def __init__(self) -> None:
        super().__init__("EVENT_ALREADY_STARTED")


class AlreadyParticipatingError(ApplicationError):
    def __init__(self) -> None:
        super().__init__("ALREADY_PARTICIPATING")


class EventNotFullError(ApplicationError):
    def __init__(self) -> None:
        super().__init__("EVENT_NOT_FULL")


class WaitlistRequiresRequestError(ApplicationError):
    """An Approval event, or a user under the reliability restriction, sends a join request
    instead of waiting (Q-PARTICIPATIONS-9)."""

    def __init__(self) -> None:
        super().__init__("WAITLIST_REQUIRES_REQUEST")


class NotWaitlistedError(ApplicationError):
    def __init__(self) -> None:
        super().__init__("NOT_WAITLISTED")


class NotParticipatingError(ApplicationError):
    def __init__(self) -> None:
        super().__init__("NOT_PARTICIPATING")


class NotEventOrganizerError(ApplicationError):
    """NOT_EVENT_ORGANIZER (403): the operation is for the event's Organizer only."""

    def __init__(self) -> None:
        super().__init__("NOT_EVENT_ORGANIZER")


class EventNotJoinableError(ApplicationError):
    """EVENT_NOT_JOINABLE (409): the event is frozen, cancelled or has no counter row yet."""

    def __init__(self) -> None:
        super().__init__("EVENT_NOT_JOINABLE")


class WaitlistEntryNotFoundError(ApplicationError):
    def __init__(self) -> None:
        super().__init__("WAITLIST_ENTRY_NOT_FOUND")


class ConfirmationWindowNotOpenError(ApplicationError):
    """CONFIRMATION_WINDOW_NOT_OPEN (409): before `start - 24 h`; `retry_at` is the window start."""

    def __init__(self, retry_at: datetime) -> None:
        super().__init__("CONFIRMATION_WINDOW_NOT_OPEN", {"retry_at": retry_at})


class ConfirmationWindowClosedError(ApplicationError):
    def __init__(self) -> None:
        super().__init__("CONFIRMATION_WINDOW_CLOSED")


class ParticipantListMembersOnlyError(ApplicationError):
    """PARTICIPANT_LIST_MEMBERS_ONLY (403): the list is for the Organizer and going participants
    (BRQ-05 R11)."""

    def __init__(self) -> None:
        super().__init__("PARTICIPANT_LIST_MEMBERS_ONLY")


class ReleaseNotYetAllowedError(ApplicationError):
    """RELEASE_NOT_YET_ALLOWED (409): before `start - 2 h`; `retry_at` is that moment (BRQ-05 R8)."""

    def __init__(self, retry_at: datetime) -> None:
        super().__init__("RELEASE_NOT_YET_ALLOWED", {"retry_at": retry_at})
