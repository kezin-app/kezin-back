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
    """EVENT_FULL (409): no free seat on an Open event; the client offers the Waitlist."""

    def __init__(self) -> None:
        super().__init__("EVENT_FULL", {"offer": ErrorOffer.JOIN_WAITLIST})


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
