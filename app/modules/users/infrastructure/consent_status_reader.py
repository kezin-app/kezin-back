"""INTERIM (epic 2): users `ConsentStatusReader` without consent records (auth-design.md,
user decision 2026-11-25). The users epic replaces it with the reader over consent records."""

from collections.abc import Collection, Mapping, Sequence
from uuid import UUID

from app.modules.users.infrastructure.account_reader import not_in_interim


class InterimConsentStatusReader:
    """INTERIM (epic 2): `ConsentStatusReader` without consent records.

    No consent records exist before the users epic, so `has_pending_consents` is always
    `False`. The users epic replaces it with the reader over its consent records (C1-C5).
    """

    async def has_pending_consents(self, user_id: UUID) -> bool:
        return False

    async def get_marketing_consents(self, user_ids: Collection[UUID]) -> Mapping[UUID, bool]:
        not_in_interim("ConsentStatusReader.get_marketing_consents")

    async def list_marketing_consenting_user_ids(self, offset: int, limit: int) -> Sequence[UUID]:
        not_in_interim("ConsentStatusReader.list_marketing_consenting_user_ids")
