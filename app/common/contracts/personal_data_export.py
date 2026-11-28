"""Personal data export port. Contract owner and consumer: users (builds the export file,
BRQ-02 S6.1, R8, AC10). Implemented by: events, participations, attendances, chats, reports.

One implementation per contributing module, bound in `app/core/dependencies.py` as
`Mapping[str, PersonalDataExportProvider]` keyed by `module`; a missing implementer fails at
startup.
"""

from collections.abc import Mapping
from typing import Protocol
from uuid import UUID


class PersonalDataExportProvider(Protocol):
    module: str

    async def export_user_data(self, user_id: UUID) -> Mapping[str, object]: ...

    # JSON-serializable; the user's own data only; other people appear as "participant" without
    # identity
