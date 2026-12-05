from uuid import UUID

from app.common.clock import Clock, utc_now
from app.modules.incidents.application.dto import AuthorityNoticeDto, IncidentOperator
from app.modules.incidents.application.mappers.authority_notice_mapper import (
    authority_notice_facts,
)
from app.modules.incidents.application.texts.authority_notice_text import authority_notice_texts
from app.modules.incidents.domain.exceptions import IncidentNotFoundError
from app.modules.incidents.domain.interfaces.repositories import IncidentRepository


class GetAuthorityNoticeUseCase:
    """`admin_incidents_get_authority_notice` (incidents.admin.yaml; BRQ-13 S5 step 2, R10).

    Roles: super_admin, admin. The notice to the authorized body in Russian and Kazakh,
    prefilled from the incident, its measure steps, its user notices and the operator
    settings. No side effect: nothing is sent, stored or audited (staff send the text outside
    Kezin and record `notify_authority`). Unknown id: `INCIDENT_NOT_FOUND`.
    """

    def __init__(
        self,
        incidents: IncidentRepository,
        operator: IncidentOperator,
        clock: Clock = utc_now,
    ) -> None:
        self._incidents = incidents
        self._operator = operator
        self._clock = clock

    async def execute(self, incident_id: UUID) -> AuthorityNoticeDto:
        incident = await self._incidents.get_incident(incident_id)
        if incident is None:
            raise IncidentNotFoundError()
        steps = await self._incidents.list_steps(incident_id)
        notices = await self._incidents.list_user_notices(incident_id)
        texts = authority_notice_texts(
            authority_notice_facts(incident, steps, notices, self._operator)
        )
        return AuthorityNoticeDto(
            incident_id=incident.id,
            operator_name=self._operator.name,
            operator_contact=self._operator.contact,
            text_ru=texts.ru,
            text_kk=texts.kk,
            generated_at=self._clock(),
        )
