"""`PersonalDataExportProvider` of events (`_ports.md`; BRQ-02 S6.1, R8, AC10).

The export job passes no session, so the provider opens one read session per call through
`sessions` and never writes. Bound in `app/core/dependencies.py` and listed in
`EXPECTED_EXPORT_MODULES`.
"""

from collections.abc import Callable, Mapping
from contextlib import AbstractAsyncContextManager
from uuid import UUID

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.exceptions.base import DependencyUnavailableError
from app.modules.events.application.mappers.event_export_mapper import export_section
from app.modules.events.domain.interfaces.repositories import EventRepository


class EventsPersonalDataExportService:
    module = "events"

    def __init__(
        self,
        sessions: Callable[[], AbstractAsyncContextManager[AsyncSession]],
        repository_for: Callable[[AsyncSession], EventRepository],
    ) -> None:
        self._sessions = sessions
        self._repository_for = repository_for

    async def export_user_data(self, user_id: UUID) -> Mapping[str, object]:
        try:
            async with self._sessions() as session:
                repository = self._repository_for(session)
                events = await repository.list_for_export(user_id)
                saves = await repository.list_saved_for_export(user_id)
                await session.rollback()
        except SQLAlchemyError as exc:
            raise DependencyUnavailableError("database") from exc
        return export_section(events, saves)
