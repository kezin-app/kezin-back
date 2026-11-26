"""INTERIM (epic 3): stands in for reports `OpenMattersReader` until the reports epic.

No case exists yet, so no data of a user is held open.
"""

from uuid import UUID

from app.common.contracts.open_matters import OpenMatter


class EmptyOpenMattersReader:
    """INTERIM (epic 3): stands in for reports `OpenMattersReader` until the reports epic."""

    async def get_open_matters(self, user_id: UUID) -> tuple[OpenMatter, ...]:
        return ()
