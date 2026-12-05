import logging
from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.admin.audit import AdminAuditContext, audit_write
from app.common.authorization.entities import StaffPrincipal
from app.common.clock import Clock, utc_now
from app.common.contracts.people import PersonReader
from app.modules.incidents.application.dto import IncidentDto, RecordStepCommand
from app.modules.incidents.application.operations.load_incident_operation import load_incident
from app.modules.incidents.domain.entities import IncidentStep
from app.modules.incidents.domain.enums import IncidentStepKind
from app.modules.incidents.domain.exceptions import (
    IncidentNotFoundError,
    IncidentStepOrderInvalidError,
)
from app.modules.incidents.domain.interfaces.repositories import IncidentRepository, UnitOfWork
from app.modules.incidents.domain.rules.step_order import IncidentLifecycle, apply_step

logger = logging.getLogger(__name__)


class RecordStepUseCase:
    """`admin_incidents_record_step` (incidents.admin.yaml; BRQ-13 S5 steps 2-3, R6, A14, 4.6;
    SPEC CAP-4, DEC-I2, DEC-I4, DEC-I5).

    Roles: super_admin, admin. Appends one immutable step; a correction is a new `note`. The
    status moves per `domain/rules/step_order.py`; `assess` stores its classification on the
    incident and `notify_authority` sets `authority_notified_at` to the step's `done_at`.
    `notify_users` is not recordable here: only the user notice operation records it.

    The clock is read once: it is the step's `recorded_at` and decides `is_authority_overdue` of
    the answer. One transaction, lock order: (1) the incident row (`SELECT … FOR UPDATE`, held
    until the commit, so two steps of one incident are decided one after the other on fresh
    state), (2) the rule on the locked state, (3) the step insert, (4) the lifecycle update,
    (5) the answer read (steps, notices, staff names), (6) the audit entry last, then commit.

    The log line carries ids and the step kind only: the note may hold third-party personal data.
    """

    def __init__(
        self,
        incidents: IncidentRepository,
        people: PersonReader,
        audit: AdminAuditContext,
        session: AsyncSession,
        unit_of_work: UnitOfWork,
        clock: Clock = utc_now,
    ) -> None:
        self._incidents = incidents
        self._people = people
        self._audit = audit
        self._session = session
        self._unit_of_work = unit_of_work
        self._clock = clock

    async def execute(
        self, principal: StaffPrincipal, incident_id: UUID, command: RecordStepCommand
    ) -> IncidentDto:
        if command.kind is IncidentStepKind.NOTIFY_USERS:
            raise IncidentStepOrderInvalidError()
        now = self._clock()
        try:
            incident = await self._incidents.get_incident_for_update(incident_id)
            if incident is None:
                raise IncidentNotFoundError()
            transition = apply_step(
                IncidentLifecycle(
                    status=incident.status,
                    classification=incident.classification,
                    authority_notified=incident.authority_notified_at is not None,
                ),
                command.kind,
                command.classification,
            )
            step = IncidentStep(
                id=uuid4(),
                incident_id=incident.id,
                kind=command.kind,
                done_at=command.done_at,
                note=command.note,
                evidence_ref=command.evidence_ref,
                classification=transition.classification,
                recorded_by=principal.user_id,
                recorded_at=now,
            )
            await self._incidents.insert_step(step)
            if (
                transition.status is not incident.status
                or transition.classification is not None
                or transition.sets_authority_notified
            ):
                await self._incidents.update_lifecycle(
                    incident.id,
                    status=transition.status,
                    classification=transition.classification,
                    authority_notified_at=(
                        command.done_at if transition.sets_authority_notified else None
                    ),
                )
            result = await load_incident(self._incidents, self._people, incident.id, now)
            await audit_write(
                self._audit,
                self._session,
                principal,
                action="incidents.incident.record_step",
                module="incidents",
                object_type="incident",
                object_id=incident.id,
                details={
                    "incident_number": incident.incident_number,
                    "step_id": str(step.id),
                    "kind": step.kind.value,
                    "status": transition.status.value,
                },
            )
            await self._unit_of_work.commit()
        except BaseException:
            await self._unit_of_work.rollback()
            raise
        logger.info(
            "incident_step_recorded incident_id=%s step_id=%s kind=%s status=%s",
            incident.id,
            step.id,
            step.kind.value,
            transition.status.value,
        )
        return result
