"""The incident screen of one incident (`AdminIncidentResponse`), reused by every use case that
answers with it: get, create and, in later stories, record step, notify users and close."""

from datetime import datetime
from uuid import UUID

from app.common.contracts.people import PersonReader
from app.modules.incidents.application.dto import IncidentDto
from app.modules.incidents.application.mappers.incident_mapper import incident_dto, staff_ids
from app.modules.incidents.domain.exceptions import IncidentNotFoundError
from app.modules.incidents.domain.interfaces.repositories import IncidentRepository


async def load_incident(
    incidents: IncidentRepository,
    people: PersonReader,
    incident_id: UUID,
    now: datetime,
) -> IncidentDto:
    """Read the incident, its steps and notices and the staff names. `now` is the caller's single
    clock read (it decides `is_authority_overdue`). Raises `IncidentNotFoundError`."""
    incident = await incidents.get_incident(incident_id)
    if incident is None:
        raise IncidentNotFoundError()
    steps = await incidents.list_steps(incident_id)
    notices = await incidents.list_user_notices(incident_id)
    refs = await people.get_person_refs(staff_ids(incident, steps, notices))
    return incident_dto(incident, steps, notices, refs, now)
