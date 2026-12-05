from app.common.exceptions.base import ApplicationError


class RequestNotFoundError(ApplicationError):
    """Not the caller's, or purged: one answer, no existence leak (REQUEST_NOT_FOUND)."""

    def __init__(self) -> None:
        super().__init__("REQUEST_NOT_FOUND")
