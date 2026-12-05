from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.blocks import BlockReader
from app.common.contracts.event_facts import EventReader
from app.common.contracts.event_membership import EventMembershipReader
from app.core.database import get_db
from app.core.dependencies import (
    get_block_reader,
    get_event_membership_reader,
    get_event_reader,
)
from app.modules.chats.application.use_cases.get_chat import GetChatUseCase
from app.modules.chats.application.use_cases.get_chat_by_event import GetChatByEventUseCase
from app.modules.chats.infrastructure.persistence.sqlalchemy_repositories import (
    SqlAlchemyChatRepository,
)


def get_chat_by_event_use_case(
    session: AsyncSession = Depends(get_db),
    events: EventReader = Depends(get_event_reader),
    memberships: EventMembershipReader = Depends(get_event_membership_reader),
    blocks: BlockReader = Depends(get_block_reader),
) -> GetChatByEventUseCase:
    return GetChatByEventUseCase(SqlAlchemyChatRepository(session), events, memberships, blocks)


GetChatByEventUseCaseDep = Annotated[GetChatByEventUseCase, Depends(get_chat_by_event_use_case)]


def get_chat_use_case(
    session: AsyncSession = Depends(get_db),
    events: EventReader = Depends(get_event_reader),
    memberships: EventMembershipReader = Depends(get_event_membership_reader),
    blocks: BlockReader = Depends(get_block_reader),
) -> GetChatUseCase:
    return GetChatUseCase(SqlAlchemyChatRepository(session), events, memberships, blocks)


GetChatUseCaseDep = Annotated[GetChatUseCase, Depends(get_chat_use_case)]
