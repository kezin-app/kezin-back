"""Consent status port. Owner: users. Consumers: auth (`consent_required`), notifications (C5).

C5 is owned by users; notifications keeps no consent copy and reads it at send time.
"""

from collections.abc import Collection, Mapping, Sequence
from typing import Protocol
from uuid import UUID


class ConsentStatusReader(Protocol):
    async def has_pending_consents(self, user_id: UUID) -> bool: ...

    async def get_marketing_consents(
        self, user_ids: Collection[UUID]
    ) -> Mapping[UUID, bool]: ...  # C5, read at send time

    async def list_marketing_consenting_user_ids(
        self, offset: int, limit: int
    ) -> Sequence[UUID]: ...
