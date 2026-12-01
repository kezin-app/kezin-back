from collections.abc import Sequence
from datetime import date, datetime
from typing import Protocol
from uuid import UUID

from app.common.pagination.schemas import SortingMethod
from app.modules.audits.domain.entities import (
    AccessEntryFields,
    AccessEntryFilter,
    ActionEntryFields,
    ActionEntryFilter,
    ActionEntryRecord,
    StoredActionEntry,
)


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

    async def purge_expired(self, today: date) -> int:
        """Delete the entries with `purge_after < today` under the purge setting and return the
        count. The setting holds only inside the caller's transaction and is cleared again."""
        ...


class AuditReadRepository(Protocol):
    """The admin reads. `sort_key` is one of `AUDIT_SORT_KEYS`; entries with the same time keep
    a stable order."""

    async def list_action_entries(
        self,
        entry_filter: ActionEntryFilter,
        *,
        offset: int,
        limit: int,
        sort_key: str,
        sorting_method: SortingMethod,
    ) -> Sequence[ActionEntryRecord]: ...

    async def count_action_entries(self, entry_filter: ActionEntryFilter) -> int: ...

    async def get_action_entry(self, entry_id: UUID) -> ActionEntryRecord | None: ...

    async def list_access_entries(
        self,
        entry_filter: AccessEntryFilter,
        *,
        offset: int,
        limit: int,
        sort_key: str,
        sorting_method: SortingMethod,
    ) -> Sequence[AccessEntryFields]: ...

    async def count_access_entries(self, entry_filter: AccessEntryFilter) -> int: ...


class AuditChainRepository(Protocol):
    async def entries_in_window(
        self, start: datetime, end: datetime, *, after_seq: int, limit: int
    ) -> list[StoredActionEntry]:
        """Entries with `start <= occurred_at < end` and `seq > after_seq`, in `seq` order."""
        ...

    async def entry_before(self, seq: int) -> StoredActionEntry | None:
        """The entry with the highest `seq` below `seq`, or none."""
        ...
