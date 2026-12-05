from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.blocks import BlockReader
from app.common.contracts.event_facts import EventReader
from app.common.contracts.event_join_rights import EventJoinRightReader
from app.core.database import get_db
from app.core.dependencies import (
    get_block_reader,
    get_event_join_right_reader,
    get_event_reader,
)
from app.modules.participations.application.use_cases.get_my_participation import (
    GetMyParticipationUseCase,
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
