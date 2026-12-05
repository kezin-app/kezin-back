import logging
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.admin.audit import AdminAuditContext, audit_write
from app.common.authorization.entities import StaffPrincipal
from app.common.clock import Clock, utc_now
from app.common.contracts.people import PersonReader
from app.common.events.outbox import EventOutbox
from app.modules.incidents.application.dto import CloseIncidentCommand, IncidentDto
from app.modules.incidents.application.operations.load_incident_operation import load_incident
from app.modules.incidents.domain.enums import IncidentStepKind
from app.modules.incidents.domain.events import incident_closed_event
from app.modules.incidents.domain.exceptions import IncidentNotFoundError
from app.modules.incidents.domain.interfaces.repositories import IncidentRepository, UnitOfWork
from app.modules.incidents.domain.rules.closing import ClosingState, closing_justification

logger = logging.getLogger(__name__)


class CloseIncidentUseCase:
    """`admin_incidents_close_incident` (incidents.admin.yaml; BRQ-13 S5 step 4, A14, R6, 4.6;
    SPEC CAP-7, DEC-I6).

    Roles: super_admin, admin. A `personal_data_breach` closes only with
    `authority_notified_at`, `users_notified_at` and a `remediate` step; a
    `not_personal_data_breach` closes from any open status with its justification
    (`domain/rules/closing.py`). Root cause, fix, justification and `closed_at/by` are written
    once; the database refuses every later change of a closed incident.

    The clock is read once: it is `closed_at`, the event's `closed_at` and decides
    `is_authority_overdue` of the answer. One transaction, lock order: (1) the incident row
    (`SELECT … FOR UPDATE`, held until the commit, so a concurrent step, notice or second close
    waits and then sees the closed row), (2) the steps of the locked incident and the rule,
    (3) the close update, (4) the `incidents.incident.closed` outbox row, (5) the answer read,
    (6) the audit entry last, then commit.

    The log line carries ids and the classification only: root cause, fix and justification may
    hold third-party personal data.
    """

    def __init__(
        self,
        incidents: IncidentRepository,
        people: PersonReader,
        outbox: EventOutbox,
        audit: AdminAuditContext,
        session: AsyncSession,
        unit_of_work: UnitOfWork,
        clock: Clock = utc_now,
    ) -> None:
        self._incidents = incidents
        self._people = people
        self._outbox = outbox
        self._audit = audit
        self._session = session
        self._unit_of_work = unit_of_work
        self._clock = clock

    async def execute(
        self, principal: StaffPrincipal, incident_id: UUID, command: CloseIncidentCommand
    ) -> IncidentDto:
        now = self._clock()
        try:
            incident = await self._incidents.get_incident_for_update(incident_id)
            if incident is None:
                raise IncidentNotFoundError()
            steps = await self._incidents.list_steps(incident.id)
            justification = closing_justification(
                ClosingState(
                    status=incident.status,
                    classification=incident.classification,
                    authority_notified=incident.authority_notified_at is not None,
                    users_notified=incident.users_notified_at is not None,
                    remediated=any(step.kind is IncidentStepKind.REMEDIATE for step in steps),
                ),
                command.not_breach_justification,
            )
            await self._incidents.close_incident(
                incident.id,
                root_cause=command.root_cause,
                fix=command.fix,
                not_breach_justification=justification,
                closed_at=now,
                closed_by=principal.user_id,
            )
            await self._outbox.emit(
                incident_closed_event(incident.id, incident.classification, now)
            )
            result = await load_incident(self._incidents, self._people, incident.id, now)
            await audit_write(
                self._audit,
                self._session,
                principal,
                action="incidents.incident.close",
                module="incidents",
                object_type="incident",
                object_id=incident.id,
                details={
                    "incident_number": incident.incident_number,
                    "classification": incident.classification.value,
                    "previous_status": incident.status.value,
                },
            )
            await self._unit_of_work.commit()
        except BaseException:
            await self._unit_of_work.rollback()
            raise
        logger.info(
            "incident_closed incident_id=%s incident_number=%s classification=%s",
            incident.id,
            incident.incident_number,
            incident.classification.value,
        )
        return result
