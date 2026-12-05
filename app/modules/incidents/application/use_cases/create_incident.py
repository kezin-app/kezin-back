import logging
from uuid import uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.admin.audit import AdminAuditContext, audit_write
from app.common.authorization.entities import StaffPrincipal
from app.common.clock import Clock, utc_now
from app.common.contracts.people import PersonReader
from app.common.contracts.working_days import WorkingDayCalendarReader
from app.common.events.outbox import EventOutbox
from app.modules.incidents.application.dto import CreateIncidentCommand, IncidentDto
from app.modules.incidents.application.mappers.incident_mapper import (
    incident_dto,
    registered_incident,
)
from app.modules.incidents.domain.entities import IncidentDraft, NewIncident
from app.modules.incidents.domain.events import incident_registered_event
from app.modules.incidents.domain.exceptions import IncidentDiscoveredInFutureError
from app.modules.incidents.domain.interfaces.repositories import IncidentRepository, UnitOfWork
from app.modules.incidents.domain.rules.authority_deadline import (
    AUTHORITY_WORKING_DAYS,
    is_discovered_in_future,
)
from app.modules.incidents.domain.rules.incident_number import incident_number, numbering_year

logger = logging.getLogger(__name__)


class CreateIncidentUseCase:
    """`admin_incidents_create_incident` (incidents.admin.yaml; BRQ-13 S5 steps 1-2, R6, R10,
    AC11, 4.7 incident; Q-INCIDENTS-1).

    Roles: super_admin, admin. The clock is read once: it decides the future check, the
    registration time and the numbering year (Asia/Almaty). `authority_due_at` is
    `discovered_at` + 1 working day through `WorkingDayCalendarReader`; it and the registrant's
    name (`PersonReader`) are read before any write, so no lock is held during them.

    One transaction, lock order: (1) the `incident_counter` row of the year (incremented with
    an upsert, which locks it until the commit, so concurrent registrations wait and the
    numbers have no gaps; a rollback gives the number back), (2) the incident insert, (3) the
    outbox row of `incidents.incident.registered`, (4) the audit entry last (the audits
    implementation holds its advisory lock until the commit), then commit. The answer is built
    from the values in hand, so nothing can fail after the commit and tempt a retry that would
    register the incident twice.

    The log line carries the number and the id only: incident text may hold third-party
    personal data.
    """

    def __init__(
        self,
        incidents: IncidentRepository,
        calendar: WorkingDayCalendarReader,
        people: PersonReader,
        outbox: EventOutbox,
        audit: AdminAuditContext,
        session: AsyncSession,
        unit_of_work: UnitOfWork,
        clock: Clock = utc_now,
    ) -> None:
        self._incidents = incidents
        self._calendar = calendar
        self._people = people
        self._outbox = outbox
        self._audit = audit
        self._session = session
        self._unit_of_work = unit_of_work
        self._clock = clock

    async def execute(
        self, principal: StaffPrincipal, command: CreateIncidentCommand
    ) -> IncidentDto:
        now = self._clock()
        if is_discovered_in_future(command.discovered_at, now):
            raise IncidentDiscoveredInFutureError()
        authority_due_at = await self._calendar.add_working_days(
            command.discovered_at, AUTHORITY_WORKING_DAYS
        )
        refs = await self._people.get_person_refs([principal.user_id])
        year = numbering_year(now)
        try:
            sequence = await self._incidents.take_next_sequence(year)
            incident = NewIncident(
                id=uuid4(),
                incident_number=incident_number(year, sequence),
                draft=IncidentDraft(
                    title=command.title,
                    description=command.description,
                    discovered_at=command.discovered_at,
                    responsible_person=command.responsible_person,
                    systems=command.systems,
                    data_categories=command.data_categories,
                    subjects_count_estimate=command.subjects_count_estimate,
                    consequences=command.consequences,
                ),
                registered_at=now,
                registered_by=principal.user_id,
                authority_due_at=authority_due_at,
            )
            await self._incidents.insert_incident(incident)
            await self._outbox.emit(incident_registered_event(incident))
            await audit_write(
                self._audit,
                self._session,
                principal,
                action="incidents.incident.create",
                module="incidents",
                object_type="incident",
                object_id=incident.id,
                details={"incident_number": incident.incident_number},
            )
            await self._unit_of_work.commit()
        except BaseException:
            await self._unit_of_work.rollback()
            raise
        logger.info(
            "incident_registered incident_id=%s incident_number=%s",
            incident.id,
            incident.incident_number,
        )
        return incident_dto(registered_incident(incident), [], [], refs, now)
