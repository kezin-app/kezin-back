from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.admin.audit import AdminAuditContext
from app.common.contracts.blocks import BlockReader
from app.common.contracts.eligibility import ParticipantEligibilityReader
from app.common.contracts.event_facts import EventReader
from app.common.contracts.event_join_rights import EventJoinRightReader, PrivateLinkUseService
from app.common.contracts.people import PersonReader
from app.common.events.outbox import EventOutbox
from app.core.database import SqlAlchemyUnitOfWork, get_db
from app.core.dependencies import (
    get_admin_audit_context,
    get_block_reader,
    get_event_join_right_reader,
    get_event_outbox,
    get_event_reader,
    get_participant_eligibility_reader,
    get_person_reader,
    get_private_link_use_service,
)
from app.modules.participations.application.use_cases.approve_join_request import (
    ApproveJoinRequestUseCase,
)
from app.modules.participations.application.use_cases.cancel_join_request import (
    CancelJoinRequestUseCase,
)
from app.modules.participations.application.use_cases.confirm_attendance import (
    ConfirmAttendanceUseCase,
)
from app.modules.participations.application.use_cases.decline_join_request import (
    DeclineJoinRequestUseCase,
)
from app.modules.participations.application.use_cases.get_my_participation import (
    GetMyParticipationUseCase,
)
from app.modules.participations.application.use_cases.get_organizer_stats import (
    GetOrganizerStatsUseCase,
)
from app.modules.participations.application.use_cases.join_event import JoinEventUseCase
from app.modules.participations.application.use_cases.join_waitlist import JoinWaitlistUseCase
from app.modules.participations.application.use_cases.leave_event import LeaveEventUseCase
from app.modules.participations.application.use_cases.leave_waitlist import LeaveWaitlistUseCase
from app.modules.participations.application.use_cases.list_admin_participations import (
    ListAdminParticipationsUseCase,
)
from app.modules.participations.application.use_cases.list_join_requests import (
    ListJoinRequestsUseCase,
)
from app.modules.participations.application.use_cases.list_members import ListMembersUseCase
from app.modules.participations.application.use_cases.list_roster import ListRosterUseCase
from app.modules.participations.application.use_cases.list_waitlist import ListWaitlistUseCase
from app.modules.participations.application.use_cases.promote_waitlist_entry import (
    PromoteWaitlistEntryUseCase,
)
from app.modules.participations.application.use_cases.release_unconfirmed import (
    ReleaseUnconfirmedUseCase,
)
from app.modules.participations.domain.interfaces.repositories import (
    AdminParticipationRepository,
)
from app.modules.participations.infrastructure.persistence.sqlalchemy_admin_participation_repository import (
    SqlAlchemyAdminParticipationRepository,
)
from app.modules.participations.infrastructure.persistence.sqlalchemy_repositories import (
    SqlAlchemyParticipationRepository,
)


def get_participation_repository(
    session: AsyncSession = Depends(get_db),
) -> SqlAlchemyParticipationRepository:
    return SqlAlchemyParticipationRepository(session)


def get_my_participation_use_case(
    participations: SqlAlchemyParticipationRepository = Depends(get_participation_repository),
    events: EventReader = Depends(get_event_reader),
    blocks: BlockReader = Depends(get_block_reader),
    join_rights: EventJoinRightReader = Depends(get_event_join_right_reader),
) -> GetMyParticipationUseCase:
    return GetMyParticipationUseCase(participations, events, blocks, join_rights)


GetMyParticipationUseCaseDep = Annotated[
    GetMyParticipationUseCase, Depends(get_my_participation_use_case)
]


def join_event_use_case(
    session: AsyncSession = Depends(get_db),
    participations: SqlAlchemyParticipationRepository = Depends(get_participation_repository),
    events: EventReader = Depends(get_event_reader),
    eligibility: ParticipantEligibilityReader = Depends(get_participant_eligibility_reader),
    blocks: BlockReader = Depends(get_block_reader),
    join_rights: EventJoinRightReader = Depends(get_event_join_right_reader),
    private_links: PrivateLinkUseService = Depends(get_private_link_use_service),
    outbox: EventOutbox = Depends(get_event_outbox),
) -> JoinEventUseCase:
    return JoinEventUseCase(
        session,
        participations,
        events,
        eligibility,
        blocks,
        join_rights,
        private_links,
        outbox,
        SqlAlchemyUnitOfWork(session),
    )


JoinEventUseCaseDep = Annotated[JoinEventUseCase, Depends(join_event_use_case)]


def cancel_join_request_use_case(
    session: AsyncSession = Depends(get_db),
    participations: SqlAlchemyParticipationRepository = Depends(get_participation_repository),
    events: EventReader = Depends(get_event_reader),
    outbox: EventOutbox = Depends(get_event_outbox),
) -> CancelJoinRequestUseCase:
    return CancelJoinRequestUseCase(participations, events, outbox, SqlAlchemyUnitOfWork(session))


CancelJoinRequestUseCaseDep = Annotated[
    CancelJoinRequestUseCase, Depends(cancel_join_request_use_case)
]


def join_waitlist_use_case(
    session: AsyncSession = Depends(get_db),
    participations: SqlAlchemyParticipationRepository = Depends(get_participation_repository),
    events: EventReader = Depends(get_event_reader),
    eligibility: ParticipantEligibilityReader = Depends(get_participant_eligibility_reader),
    blocks: BlockReader = Depends(get_block_reader),
    join_rights: EventJoinRightReader = Depends(get_event_join_right_reader),
    private_links: PrivateLinkUseService = Depends(get_private_link_use_service),
    outbox: EventOutbox = Depends(get_event_outbox),
) -> JoinWaitlistUseCase:
    return JoinWaitlistUseCase(
        session,
        participations,
        events,
        eligibility,
        blocks,
        join_rights,
        private_links,
        outbox,
        SqlAlchemyUnitOfWork(session),
    )


JoinWaitlistUseCaseDep = Annotated[JoinWaitlistUseCase, Depends(join_waitlist_use_case)]


def leave_waitlist_use_case(
    session: AsyncSession = Depends(get_db),
    participations: SqlAlchemyParticipationRepository = Depends(get_participation_repository),
    events: EventReader = Depends(get_event_reader),
    outbox: EventOutbox = Depends(get_event_outbox),
) -> LeaveWaitlistUseCase:
    return LeaveWaitlistUseCase(participations, events, outbox, SqlAlchemyUnitOfWork(session))


LeaveWaitlistUseCaseDep = Annotated[LeaveWaitlistUseCase, Depends(leave_waitlist_use_case)]


def leave_event_use_case(
    session: AsyncSession = Depends(get_db),
    participations: SqlAlchemyParticipationRepository = Depends(get_participation_repository),
    events: EventReader = Depends(get_event_reader),
    outbox: EventOutbox = Depends(get_event_outbox),
) -> LeaveEventUseCase:
    return LeaveEventUseCase(participations, events, outbox, SqlAlchemyUnitOfWork(session))


LeaveEventUseCaseDep = Annotated[LeaveEventUseCase, Depends(leave_event_use_case)]


def list_join_requests_use_case(
    participations: SqlAlchemyParticipationRepository = Depends(get_participation_repository),
    events: EventReader = Depends(get_event_reader),
    people: PersonReader = Depends(get_person_reader),
) -> ListJoinRequestsUseCase:
    return ListJoinRequestsUseCase(participations, events, people)


ListJoinRequestsUseCaseDep = Annotated[
    ListJoinRequestsUseCase, Depends(list_join_requests_use_case)
]


def approve_join_request_use_case(
    session: AsyncSession = Depends(get_db),
    participations: SqlAlchemyParticipationRepository = Depends(get_participation_repository),
    events: EventReader = Depends(get_event_reader),
    outbox: EventOutbox = Depends(get_event_outbox),
) -> ApproveJoinRequestUseCase:
    return ApproveJoinRequestUseCase(participations, events, outbox, SqlAlchemyUnitOfWork(session))


ApproveJoinRequestUseCaseDep = Annotated[
    ApproveJoinRequestUseCase, Depends(approve_join_request_use_case)
]


def decline_join_request_use_case(
    session: AsyncSession = Depends(get_db),
    participations: SqlAlchemyParticipationRepository = Depends(get_participation_repository),
    events: EventReader = Depends(get_event_reader),
    outbox: EventOutbox = Depends(get_event_outbox),
) -> DeclineJoinRequestUseCase:
    return DeclineJoinRequestUseCase(participations, events, outbox, SqlAlchemyUnitOfWork(session))


DeclineJoinRequestUseCaseDep = Annotated[
    DeclineJoinRequestUseCase, Depends(decline_join_request_use_case)
]


def list_waitlist_use_case(
    participations: SqlAlchemyParticipationRepository = Depends(get_participation_repository),
    events: EventReader = Depends(get_event_reader),
    people: PersonReader = Depends(get_person_reader),
) -> ListWaitlistUseCase:
    return ListWaitlistUseCase(participations, events, people)


ListWaitlistUseCaseDep = Annotated[ListWaitlistUseCase, Depends(list_waitlist_use_case)]


def promote_waitlist_entry_use_case(
    session: AsyncSession = Depends(get_db),
    participations: SqlAlchemyParticipationRepository = Depends(get_participation_repository),
    events: EventReader = Depends(get_event_reader),
    people: PersonReader = Depends(get_person_reader),
    outbox: EventOutbox = Depends(get_event_outbox),
) -> PromoteWaitlistEntryUseCase:
    return PromoteWaitlistEntryUseCase(
        participations, events, people, outbox, SqlAlchemyUnitOfWork(session)
    )


PromoteWaitlistEntryUseCaseDep = Annotated[
    PromoteWaitlistEntryUseCase, Depends(promote_waitlist_entry_use_case)
]


def confirm_attendance_use_case(
    session: AsyncSession = Depends(get_db),
    participations: SqlAlchemyParticipationRepository = Depends(get_participation_repository),
    events: EventReader = Depends(get_event_reader),
    outbox: EventOutbox = Depends(get_event_outbox),
) -> ConfirmAttendanceUseCase:
    return ConfirmAttendanceUseCase(participations, events, outbox, SqlAlchemyUnitOfWork(session))


ConfirmAttendanceUseCaseDep = Annotated[
    ConfirmAttendanceUseCase, Depends(confirm_attendance_use_case)
]


def list_members_use_case(
    participations: SqlAlchemyParticipationRepository = Depends(get_participation_repository),
    events: EventReader = Depends(get_event_reader),
    blocks: BlockReader = Depends(get_block_reader),
    join_rights: EventJoinRightReader = Depends(get_event_join_right_reader),
    people: PersonReader = Depends(get_person_reader),
) -> ListMembersUseCase:
    return ListMembersUseCase(participations, events, blocks, join_rights, people)


ListMembersUseCaseDep = Annotated[ListMembersUseCase, Depends(list_members_use_case)]


def list_roster_use_case(
    participations: SqlAlchemyParticipationRepository = Depends(get_participation_repository),
    events: EventReader = Depends(get_event_reader),
    people: PersonReader = Depends(get_person_reader),
) -> ListRosterUseCase:
    return ListRosterUseCase(participations, events, people)


ListRosterUseCaseDep = Annotated[ListRosterUseCase, Depends(list_roster_use_case)]


def get_organizer_stats_use_case(
    participations: SqlAlchemyParticipationRepository = Depends(get_participation_repository),
    events: EventReader = Depends(get_event_reader),
) -> GetOrganizerStatsUseCase:
    return GetOrganizerStatsUseCase(participations, events)


GetOrganizerStatsUseCaseDep = Annotated[
    GetOrganizerStatsUseCase, Depends(get_organizer_stats_use_case)
]


def release_unconfirmed_use_case(
    session: AsyncSession = Depends(get_db),
    participations: SqlAlchemyParticipationRepository = Depends(get_participation_repository),
    events: EventReader = Depends(get_event_reader),
    outbox: EventOutbox = Depends(get_event_outbox),
) -> ReleaseUnconfirmedUseCase:
    return ReleaseUnconfirmedUseCase(participations, events, outbox, SqlAlchemyUnitOfWork(session))


ReleaseUnconfirmedUseCaseDep = Annotated[
    ReleaseUnconfirmedUseCase, Depends(release_unconfirmed_use_case)
]


def get_admin_participation_repository(
    session: AsyncSession = Depends(get_db),
) -> SqlAlchemyAdminParticipationRepository:
    return SqlAlchemyAdminParticipationRepository(session)


def list_admin_participations_use_case(
    participations: AdminParticipationRepository = Depends(get_admin_participation_repository),
    events: EventReader = Depends(get_event_reader),
    audit: AdminAuditContext = Depends(get_admin_audit_context),
) -> ListAdminParticipationsUseCase:
    return ListAdminParticipationsUseCase(participations, events, audit)


ListAdminParticipationsUseCaseDep = Annotated[
    ListAdminParticipationsUseCase, Depends(list_admin_participations_use_case)
]
