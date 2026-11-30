from typing import Protocol

from app.modules.audits.domain.entities import AccessEntryFields, ActionEntryFields


class AuditActionRepository(Protocol):
    async def lock_chain(self) -> None:
        """Take the transaction-level advisory lock that serializes the hash chain. Held until
        the caller's transaction ends."""
        ...

    async def latest_entry_hash(self) -> str | None:
        """`entry_hash` of the entry with the highest `seq`, or none for an empty log. Read
        after `lock_chain`."""
        ...

    async def add(
        self, entry: ActionEntryFields, *, prev_hash: str | None, entry_hash: str
    ) -> None: ...


class AuditAccessRepository(Protocol):
    async def add(self, entry: AccessEntryFields) -> None: ...
