from collections.abc import Sequence
from datetime import datetime
from typing import Protocol
from uuid import UUID

from app.modules.requests.domain.entities import Request, TimelineEntry
from app.modules.requests.domain.enums import RequestStatus, RequestType, StatusDetail


class RequestRepository(Protocol):
    async def list_for_user(
        self,
        user_id: UUID,
        *,
        active: bool | None,
        request_type: RequestType | None,
        sort_key: str,
        descending: bool,
        offset: int,
        limit: int,
        completed_after: datetime,
    ) -> tuple[Sequence[Request], int]:
        """The user's rows and the total. `active` True keeps `under_review`, False the others,
        None all. A completed row older than `completed_after` is left out (retention at read
        time, BRQ-02 R13)."""
        ...

    async def count_active(self, user_id: UUID) -> int: ...

    async def get_for_user(self, request_id: UUID, user_id: UUID) -> Request | None:
        """The row when it is the user's, else None (another user's id gives None too)."""
        ...

    async def list_timeline(self, request_id: UUID) -> Sequence[TimelineEntry]:
        """Ordered by `occurred_at`."""
        ...


class RequestProjectionRepository(Protocol):
    """The single writer of `requests` and the timeline (the projection)."""

    async def get_for_update(self, request_id: UUID) -> Request | None: ...

    async def delete_for_user(self, user_id: UUID) -> int:
        """Deletes the user's rows (the timeline cascades); returns how many."""
        ...

    async def purge_completed(self, before: datetime, *, limit: int) -> int:
        """Deletes up to `limit` rows completed before `before`; returns how many."""
        ...

    async def find_appeal_by_decision(self, decision_id: UUID) -> Request | None:
        """The appeal row whose `decision_id` is the decision (the newest when several)."""
        ...

    async def insert(self, request: Request) -> None: ...

    async def update(
        self,
        request_id: UUID,
        *,
        status: RequestStatus,
        status_detail: StatusDetail,
        reason_code: str | None,
        source_aggregate_seq: int,
        source_updated_at: datetime,
        updated_at: datetime,
        completed_at: datetime | None,
        **fields: object,
    ) -> None: ...

    async def add_timeline_entry(
        self,
        request_id: UUID,
        *,
        status_detail: StatusDetail,
        note_code: str | None,
        occurred_at: datetime,
        source_outbox_id: UUID,
    ) -> None:
        """No-op when the outbox id already wrote an entry."""
        ...
