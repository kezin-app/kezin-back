from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.admin.audit import AdminAuditContext
from app.common.authorization.entities import StaffPrincipal
from app.common.authorization.enums import StaffRole
from app.common.contracts.incident_notices import IncidentNoticeService
from app.common.contracts.people import PersonReader
from app.common.contracts.working_days import WorkingDayCalendarReader
from app.common.events.outbox import EventOutbox
from app.core.authentication import require_staff_roles
from app.core.config import get_settings
from app.core.database import SqlAlchemyUnitOfWork, get_db
from app.core.dependencies import (
    get_admin_audit_context,
    get_event_outbox,
    get_incident_notice_service,
    get_person_reader,
    get_working_day_calendar_reader,
)
from app.modules.incidents.application.dto import IncidentOperator
from app.modules.incidents.application.use_cases.close_incident import CloseIncidentUseCase
from app.modules.incidents.application.use_cases.create_incident import CreateIncidentUseCase
from app.modules.incidents.application.use_cases.get_authority_notice import (
    GetAuthorityNoticeUseCase,
)
from app.modules.incidents.application.use_cases.get_incident import GetIncidentUseCase
from app.modules.incidents.application.use_cases.list_incidents import ListIncidentsUseCase
from app.modules.incidents.application.use_cases.notify_users import NotifyUsersUseCase
from app.modules.incidents.application.use_cases.record_step import RecordStepUseCase
from app.modules.incidents.infrastructure.persistence.sqlalchemy_repositories import (
    SqlAlchemyIncidentRepository,
)

# Every incidents operation is for super_admin and admin only (Q-INCIDENTS-3).
IncidentStaffDep = Annotated[
    StaffPrincipal, Depends(require_staff_roles(StaffRole.SUPER_ADMIN, StaffRole.ADMIN))
]

# One factory per use case; later stories (23-3 to 23-6) add theirs below.


def list_incidents_use_case(session: AsyncSession = Depends(get_db)) -> ListIncidentsUseCase:
    return ListIncidentsUseCase(SqlAlchemyIncidentRepository(session))


ListIncidentsUseCaseDep = Annotated[ListIncidentsUseCase, Depends(list_incidents_use_case)]


def get_incident_use_case(
    session: AsyncSession = Depends(get_db),
    people: PersonReader = Depends(get_person_reader),
) -> GetIncidentUseCase:
    return GetIncidentUseCase(SqlAlchemyIncidentRepository(session), people)


GetIncidentUseCaseDep = Annotated[GetIncidentUseCase, Depends(get_incident_use_case)]


def create_incident_use_case(
    session: AsyncSession = Depends(get_db),
    calendar: WorkingDayCalendarReader = Depends(get_working_day_calendar_reader),
    people: PersonReader = Depends(get_person_reader),
    outbox: EventOutbox = Depends(get_event_outbox),
    audit: AdminAuditContext = Depends(get_admin_audit_context),
) -> CreateIncidentUseCase:
    return CreateIncidentUseCase(
        SqlAlchemyIncidentRepository(session),
        calendar,
        people,
        outbox,
        audit,
        session,
        SqlAlchemyUnitOfWork(session),
    )


CreateIncidentUseCaseDep = Annotated[CreateIncidentUseCase, Depends(create_incident_use_case)]


def record_step_use_case(
    session: AsyncSession = Depends(get_db),
    people: PersonReader = Depends(get_person_reader),
    audit: AdminAuditContext = Depends(get_admin_audit_context),
) -> RecordStepUseCase:
    return RecordStepUseCase(
        SqlAlchemyIncidentRepository(session),
        people,
        audit,
        session,
        SqlAlchemyUnitOfWork(session),
    )


RecordStepUseCaseDep = Annotated[RecordStepUseCase, Depends(record_step_use_case)]


def get_authority_notice_use_case(
    session: AsyncSession = Depends(get_db),
) -> GetAuthorityNoticeUseCase:
    settings = get_settings()
    return GetAuthorityNoticeUseCase(
        SqlAlchemyIncidentRepository(session),
        IncidentOperator(
            name=settings.incident_operator_name,
            contact=settings.incident_operator_contact,
        ),
    )


GetAuthorityNoticeUseCaseDep = Annotated[
    GetAuthorityNoticeUseCase, Depends(get_authority_notice_use_case)
]


def notify_users_use_case(
    session: AsyncSession = Depends(get_db),
    notices: IncidentNoticeService = Depends(get_incident_notice_service),
    people: PersonReader = Depends(get_person_reader),
    audit: AdminAuditContext = Depends(get_admin_audit_context),
) -> NotifyUsersUseCase:
    return NotifyUsersUseCase(
        SqlAlchemyIncidentRepository(session),
        notices,
        people,
        audit,
        session,
        SqlAlchemyUnitOfWork(session),
    )


NotifyUsersUseCaseDep = Annotated[NotifyUsersUseCase, Depends(notify_users_use_case)]


def close_incident_use_case(
    session: AsyncSession = Depends(get_db),
    people: PersonReader = Depends(get_person_reader),
    outbox: EventOutbox = Depends(get_event_outbox),
    audit: AdminAuditContext = Depends(get_admin_audit_context),
) -> CloseIncidentUseCase:
    return CloseIncidentUseCase(
        SqlAlchemyIncidentRepository(session),
        people,
        outbox,
        audit,
        session,
        SqlAlchemyUnitOfWork(session),
    )


CloseIncidentUseCaseDep = Annotated[CloseIncidentUseCase, Depends(close_incident_use_case)]
