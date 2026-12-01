from app.common.exceptions.base import ApplicationError


class AuditEntryNotFoundError(ApplicationError):
    """No action entry has this id."""

    def __init__(self) -> None:
        super().__init__("AUDIT_ENTRY_NOT_FOUND")


class StaffRoleUnavailableError(ApplicationError):
    """A consumed staff event names an account that is no longer a staff account (erased or
    demoted before the event was handled). The entry cannot name a role, so the delivery fails
    and is retried, then dead-lettered and logged; an entry is never written with a guessed
    role."""

    def __init__(self) -> None:
        super().__init__("AUDIT_WRITE_FAILED")
