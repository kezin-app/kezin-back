from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.blocks import BlockReader
from app.common.contracts.eligibility import ParticipantEligibilityReader
from app.common.contracts.event_facts import EventReader
from app.common.contracts.event_join_rights import EventJoinRightReader, PrivateLinkUseService
from app.common.events.outbox import EventOutbox
from app.core.database import SqlAlchemyUnitOfWork, get_db
from app.core.dependencies import (
    get_block_reader,
    get_event_join_right_reader,
    get_event_outbox,
    get_event_reader,
    get_participant_eligibility_reader,
    get_private_link_use_service,
)
from app.modules.participations.application.use_cases.cancel_join_request import (
    CancelJoinRequestUseCase,
)
from app.modules.participations.application.use_cases.get_my_participation import (
    GetMyParticipationUseCase,
)
from app.modules.participations.application.use_cases.join_event import JoinEventUseCase
from app.modules.participations.application.use_cases.join_waitlist import JoinWaitlistUseCase
from app.modules.participations.application.use_cases.leave_event import LeaveEventUseCase
from app.modules.participations.application.use_cases.leave_waitlist import LeaveWaitlistUseCase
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
