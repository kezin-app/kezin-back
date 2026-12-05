from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.admin.audit import AdminAuditContext
from app.common.contracts.blocks import BlockReader
from app.common.contracts.event_facts import EventReader
from app.common.contracts.event_join_rights import EventJoinRightReader
from app.common.contracts.event_membership import EventMembershipReader
from app.common.contracts.open_matters import OpenMattersReader
from app.common.contracts.people import PersonReader
from app.common.contracts.scanner_join import ScannerJoinService
from app.common.events.outbox import EventOutbox
from app.core.config import get_settings
from app.core.database import SqlAlchemyUnitOfWork, get_db
from app.core.dependencies import (
    get_admin_audit_context,
    get_block_reader,
    get_event_join_right_reader,
    get_event_membership_reader,
    get_event_outbox,
    get_event_reader,
    get_open_matters_reader,
    get_person_reader,
    get_scanner_join_service,
)
from app.modules.attendances.application.use_cases.create_correction import (
    CreateCorrectionUseCase,
)
from app.modules.attendances.application.use_cases.get_event_attendance import (
    GetEventAttendanceUseCase,
)
from app.modules.attendances.application.use_cases.get_my_attendance import (
    GetMyAttendanceUseCase,
)
from app.modules.attendances.application.use_cases.get_qr_code import GetQrCodeUseCase
from app.modules.attendances.application.use_cases.get_summary import GetSummaryUseCase
from app.modules.attendances.application.use_cases.list_roster import ListRosterUseCase
from app.modules.attendances.application.use_cases.submit_check_off import SubmitCheckOffUseCase
from app.modules.attendances.application.use_cases.submit_scan import SubmitScanUseCase
from app.modules.attendances.infrastructure.integrations.hmac_qr_token_signer import (
    HmacQrTokenSigner,
)
from app.modules.attendances.infrastructure.persistence.sqlalchemy_attendance_record_repository import (  # noqa: E501
    SqlAlchemyAttendanceRecordRepository,
)
from app.modules.attendances.infrastructure.persistence.sqlalchemy_event_state_repository import (
    SqlAlchemyAttendanceEventStateRepository,
)


def get_event_state_repository(
    session: AsyncSession = Depends(get_db),
) -> SqlAlchemyAttendanceEventStateRepository:
    return SqlAlchemyAttendanceEventStateRepository(session)


def get_record_repository(
    session: AsyncSession = Depends(get_db),
) -> SqlAlchemyAttendanceRecordRepository:
    return SqlAlchemyAttendanceRecordRepository(session)


def get_qr_token_signer() -> HmacQrTokenSigner:
    return HmacQrTokenSigner(get_settings().attendance_qr_secret)


def get_qr_code_use_case(
    states: SqlAlchemyAttendanceEventStateRepository = Depends(get_event_state_repository),
    records: SqlAlchemyAttendanceRecordRepository = Depends(get_record_repository),
    events: EventReader = Depends(get_event_reader),
    memberships: EventMembershipReader = Depends(get_event_membership_reader),
    signer: HmacQrTokenSigner = Depends(get_qr_token_signer),
) -> GetQrCodeUseCase:
    return GetQrCodeUseCase(states, records, events, memberships, signer)


GetQrCodeUseCaseDep = Annotated[GetQrCodeUseCase, Depends(get_qr_code_use_case)]


def get_my_attendance_use_case(
    records: SqlAlchemyAttendanceRecordRepository = Depends(get_record_repository),
    events: EventReader = Depends(get_event_reader),
    memberships: EventMembershipReader = Depends(get_event_membership_reader),
    blocks: BlockReader = Depends(get_block_reader),
    join_rights: EventJoinRightReader = Depends(get_event_join_right_reader),
) -> GetMyAttendanceUseCase:
    return GetMyAttendanceUseCase(records, events, memberships, blocks, join_rights)


GetMyAttendanceUseCaseDep = Annotated[GetMyAttendanceUseCase, Depends(get_my_attendance_use_case)]


def get_summary_use_case(
    states: SqlAlchemyAttendanceEventStateRepository = Depends(get_event_state_repository),
    records: SqlAlchemyAttendanceRecordRepository = Depends(get_record_repository),
    events: EventReader = Depends(get_event_reader),
    memberships: EventMembershipReader = Depends(get_event_membership_reader),
) -> GetSummaryUseCase:
    return GetSummaryUseCase(states, records, events, memberships)


GetSummaryUseCaseDep = Annotated[GetSummaryUseCase, Depends(get_summary_use_case)]


def get_submit_scan_use_case(
    session: AsyncSession = Depends(get_db),
    events: EventReader = Depends(get_event_reader),
    memberships: EventMembershipReader = Depends(get_event_membership_reader),
    scanner_join: ScannerJoinService = Depends(get_scanner_join_service),
    signer: HmacQrTokenSigner = Depends(get_qr_token_signer),
    outbox: EventOutbox = Depends(get_event_outbox),
) -> SubmitScanUseCase:
    return SubmitScanUseCase(
        SqlAlchemyAttendanceEventStateRepository(session),
        SqlAlchemyAttendanceRecordRepository(session),
        events,
        memberships,
        scanner_join,
        signer,
        outbox,
        session,
        SqlAlchemyUnitOfWork(session),
    )


SubmitScanUseCaseDep = Annotated[SubmitScanUseCase, Depends(get_submit_scan_use_case)]


def get_list_roster_use_case(
    states: SqlAlchemyAttendanceEventStateRepository = Depends(get_event_state_repository),
    records: SqlAlchemyAttendanceRecordRepository = Depends(get_record_repository),
    events: EventReader = Depends(get_event_reader),
    memberships: EventMembershipReader = Depends(get_event_membership_reader),
    people: PersonReader = Depends(get_person_reader),
) -> ListRosterUseCase:
    return ListRosterUseCase(states, records, events, memberships, people)


ListRosterUseCaseDep = Annotated[ListRosterUseCase, Depends(get_list_roster_use_case)]


def get_submit_check_off_use_case(
    session: AsyncSession = Depends(get_db),
    events: EventReader = Depends(get_event_reader),
    memberships: EventMembershipReader = Depends(get_event_membership_reader),
    outbox: EventOutbox = Depends(get_event_outbox),
) -> SubmitCheckOffUseCase:
    return SubmitCheckOffUseCase(
        SqlAlchemyAttendanceEventStateRepository(session),
        SqlAlchemyAttendanceRecordRepository(session),
        events,
        memberships,
        outbox,
        SqlAlchemyUnitOfWork(session),
    )


SubmitCheckOffUseCaseDep = Annotated[SubmitCheckOffUseCase, Depends(get_submit_check_off_use_case)]


def get_event_attendance_use_case(
    states: SqlAlchemyAttendanceEventStateRepository = Depends(get_event_state_repository),
    records: SqlAlchemyAttendanceRecordRepository = Depends(get_record_repository),
    events: EventReader = Depends(get_event_reader),
    memberships: EventMembershipReader = Depends(get_event_membership_reader),
    people: PersonReader = Depends(get_person_reader),
) -> GetEventAttendanceUseCase:
    return GetEventAttendanceUseCase(states, records, events, memberships, people)


GetEventAttendanceUseCaseDep = Annotated[
    GetEventAttendanceUseCase, Depends(get_event_attendance_use_case)
]


def get_create_correction_use_case(
    session: AsyncSession = Depends(get_db),
    events: EventReader = Depends(get_event_reader),
    memberships: EventMembershipReader = Depends(get_event_membership_reader),
    people: PersonReader = Depends(get_person_reader),
    open_matters: OpenMattersReader = Depends(get_open_matters_reader),
    outbox: EventOutbox = Depends(get_event_outbox),
    audit: AdminAuditContext = Depends(get_admin_audit_context),
) -> CreateCorrectionUseCase:
    return CreateCorrectionUseCase(
        SqlAlchemyAttendanceEventStateRepository(session),
        SqlAlchemyAttendanceRecordRepository(session),
        events,
        memberships,
        people,
        open_matters,
        outbox,
        audit,
        session,
        SqlAlchemyUnitOfWork(session),
    )


CreateCorrectionUseCaseDep = Annotated[
    CreateCorrectionUseCase, Depends(get_create_correction_use_case)
]
