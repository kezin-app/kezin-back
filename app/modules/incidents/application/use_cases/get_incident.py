from uuid import UUID

from app.common.clock import Clock, utc_now
from app.common.contracts.people import PersonReader
from app.modules.incidents.application.dto import IncidentDto
from app.modules.incidents.application.operations.load_incident_operation import load_incident
from app.modules.incidents.domain.interfaces.repositories import IncidentRepository


class GetIncidentUseCase:
    """`admin_incidents_get_incident` (incidents.admin.yaml; BRQ-13 S5 steps 2-3, 4.6, 4.7).

    Roles: super_admin, admin. The incident with its derived checklist, the step log, the user
    notices (counts and channels, never the recipient ids or the texts) and the staff names
    through `PersonReader`. `is_authority_overdue` comes from one clock read (SPEC DEC-I7).
    Unknown id: `INCIDENT_NOT_FOUND`. Read-only, no audit entry (the contract names no access
    kind for it).
    """

    def __init__(
        self,
        incidents: IncidentRepository,
        people: PersonReader,
        clock: Clock = utc_now,
    ) -> None:
        self._incidents = incidents
        self._people = people
        self._clock = clock

    async def execute(self, incident_id: UUID) -> IncidentDto:
        return await load_incident(self._incidents, self._people, incident_id, self._clock())
