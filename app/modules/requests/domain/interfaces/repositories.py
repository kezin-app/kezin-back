from collections.abc import Sequence
from datetime import datetime
from typing import Protocol
from uuid import UUID

from app.modules.requests.domain.entities import Request
from app.modules.requests.domain.enums import RequestType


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
