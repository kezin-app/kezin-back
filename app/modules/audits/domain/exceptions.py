from app.common.exceptions.base import ApplicationError


class AuditEntryNotFoundError(ApplicationError):
    """No action entry has this id."""

    def __init__(self) -> None:
        super().__init__("AUDIT_ENTRY_NOT_FOUND")
