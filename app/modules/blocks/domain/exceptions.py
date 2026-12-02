from app.common.exceptions.base import ApplicationError
from app.common.responses.error_response import ErrorPresentation


class BlockTargetNotFoundError(ApplicationError):
    """The user to block does not exist, is deleted or is waiting for deletion."""

    def __init__(self) -> None:
        super().__init__("BLOCK_TARGET_NOT_FOUND")


class CannotBlockSelfError(ApplicationError):
    presentation = ErrorPresentation.INLINE

    def __init__(self) -> None:
        super().__init__(
            "CANNOT_BLOCK_SELF",
            {"field_errors": [{"field_name": "user_id", "message": "cannot_block_self"}]},
        )


class BlockTargetNotAllowedError(ApplicationError):
    """The user to block is a staff account (BRQ-11 4.2, R6)."""

    def __init__(self) -> None:
        super().__init__("BLOCK_TARGET_NOT_ALLOWED")


class BlockNotFoundError(ApplicationError):
    """The caller has no block of this user."""

    def __init__(self) -> None:
        super().__init__("BLOCK_NOT_FOUND")
