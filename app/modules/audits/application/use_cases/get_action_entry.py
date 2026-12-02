from uuid import UUID

from app.common.contracts.people import PersonReader
from app.modules.audits.application.dto import ActionEntryDto
from app.modules.audits.application.mappers.audit_actor_mapper import load_people
from app.modules.audits.application.mappers.audit_entry_mapper import action_entry_dto
from app.modules.audits.domain.exceptions import AuditEntryNotFoundError
from app.modules.audits.domain.interfaces.repositories import AuditReadRepository


class GetActionEntryUseCase:
    """`admin_audits_get_action_entry`: one entry with its details and chain hash."""

    def __init__(self, repository: AuditReadRepository, people: PersonReader) -> None:
        self._repository = repository
        self._people = people

    async def execute(self, entry_id: UUID) -> ActionEntryDto:
        record = await self._repository.get_action_entry(entry_id)
        if record is None:
            raise AuditEntryNotFoundError()
        people = await load_people(self._people, [record.entry.actor_id])
        return action_entry_dto(record, people)
