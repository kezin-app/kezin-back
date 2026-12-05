import logging
from typing import Final, Literal
from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.admin.audit import AdminAuditContext, audit_write
from app.common.authorization.entities import StaffPrincipal
from app.common.clock import Clock, utc_now
from app.common.contracts.incident_notices import IncidentNoticeService
from app.common.contracts.people import PersonReader
from app.modules.incidents.application.dto import IncidentDto, NotifyUsersCommand
from app.modules.incidents.application.operations.load_incident_operation import load_incident
from app.modules.incidents.domain.entities import IncidentStep, NewIncidentUserNotice
from app.modules.incidents.domain.enums import IncidentStepKind, NoticeAudience, NoticeChannel
from app.modules.incidents.domain.exceptions import IncidentNotFoundError
from app.modules.incidents.domain.interfaces.repositories import IncidentRepository, UnitOfWork
from app.modules.incidents.domain.rules.step_order import IncidentLifecycle, apply_step
from app.modules.incidents.domain.rules.user_notice import require_notice_content

logger = logging.getLogger(__name__)

PortAudience = Literal["listed_users", "all_active_users"]
PortChannel = Literal["in_app", "push", "sms"]

_PORT_AUDIENCE: Final[dict[NoticeAudience, PortAudience]] = {
    NoticeAudience.LISTED_USERS: "listed_users",
    NoticeAudience.ALL_ACTIVE_USERS: "all_active_users",
}
_PORT_CHANNEL: Final[dict[NoticeChannel, PortChannel]] = {
    NoticeChannel.IN_APP: "in_app",
    NoticeChannel.PUSH: "push",
    NoticeChannel.SMS: "sms",
}


class NotifyUsersUseCase:
    """`admin_incidents_notify_users` (incidents.admin.yaml; BRQ-13 S5 step 3, R10, AC11, 4.6;
    SPEC CAP-6, DEC-I5; Q-INCIDENTS-2).

    Roles: super_admin, admin. Sends the notice through notifications `IncidentNoticeService`
    (in each recipient's language, in-app and push, SMS only when the request chooses it), then
    appends the `incident_user_notices` row and a `notify_users` step, sets `users_notified_at`
    and moves the status to `users_notified` (`domain/rules/step_order.py`: allowed from
    `contained` and `authority_notified` only, so it never moves back).

    The clock is read once: it is the notice's `sent_at`, the step's `done_at` and `recorded_at`,
    `users_notified_at`, and decides `is_authority_overdue` of the answer. One transaction, lock
    order: (1) the incident row (`SELECT … FOR UPDATE`, held until the commit, so two notices of
    one incident are decided one after the other), (2) the step-order rule and the content rule on
    the locked state, (3) `IncidentNoticeService.send` on the same session (it never commits),
    (4) the notice insert, (5) the step insert, (6) the lifecycle update, (7) the answer read,
    (8) the audit entry last, then commit. A failure anywhere rolls back the whole transaction:
    no notice row and no step exist for a send that did not complete.

    Never logs or audits the texts or the user ids: the log line and the audit details carry the
    incident id and number, the notice id, audience, channels and the recipient count only.
    """

    def __init__(
        self,
        incidents: IncidentRepository,
        notices: IncidentNoticeService,
        people: PersonReader,
        audit: AdminAuditContext,
        session: AsyncSession,
        unit_of_work: UnitOfWork,
        clock: Clock = utc_now,
    ) -> None:
        self._incidents = incidents
        self._notices = notices
        self._people = people
        self._audit = audit
        self._session = session
        self._unit_of_work = unit_of_work
        self._clock = clock

    async def execute(
        self, principal: StaffPrincipal, incident_id: UUID, command: NotifyUsersCommand
    ) -> IncidentDto:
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
                IncidentStepKind.NOTIFY_USERS,
                None,
            )
            require_notice_content(command.audience, command.user_ids, command.texts)
            recipients = await self._notices.send(
                self._session,
                incident.id,
                _PORT_AUDIENCE[command.audience],
                command.user_ids,
                [_PORT_CHANNEL[channel] for channel in command.channels],
                {"ru": command.texts.ru, "kk": command.texts.kk, "en": command.texts.en},
            )
            notice = NewIncidentUserNotice(
                id=uuid4(),
                incident_id=incident.id,
                audience=command.audience,
                user_ids=command.user_ids,
                recipients_count=recipients,
                channels=command.channels,
                texts=command.texts,
                sent_at=now,
                sent_by=principal.user_id,
            )
            await self._incidents.insert_user_notice(notice)
            step = IncidentStep(
                id=uuid4(),
                incident_id=incident.id,
                kind=IncidentStepKind.NOTIFY_USERS,
                done_at=now,
                note=None,
                evidence_ref=None,
                classification=None,
                recorded_by=principal.user_id,
                recorded_at=now,
            )
            await self._incidents.insert_step(step)
            await self._incidents.update_lifecycle(
                incident.id,
                status=transition.status,
                classification=None,
                authority_notified_at=None,
                users_notified_at=now,
            )
            result = await load_incident(self._incidents, self._people, incident.id, now)
            await audit_write(
                self._audit,
                self._session,
                principal,
                action="incidents.incident.notify_users",
                module="incidents",
                object_type="incident",
                object_id=incident.id,
                details={
                    "incident_number": incident.incident_number,
                    "notice_id": str(notice.id),
                    "step_id": str(step.id),
                    "audience": notice.audience.value,
                    "channels": [channel.value for channel in notice.channels],
                    "recipients_count": recipients,
                    "status": transition.status.value,
                },
            )
            await self._unit_of_work.commit()
        except BaseException:
            await self._unit_of_work.rollback()
            raise
        logger.info(
            "incident_users_notified incident_id=%s notice_id=%s audience=%s channels=%s "
            "recipients=%s status=%s",
            incident.id,
            notice.id,
            notice.audience.value,
            ",".join(channel.value for channel in notice.channels),
            recipients,
            transition.status.value,
        )
        return result
