from datetime import timedelta
from typing import Annotated

from fastapi import Depends
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.accounts import AccountReader
from app.common.contracts.blocks import BlockReader
from app.common.contracts.event_facts import EventReader
from app.common.contracts.event_membership import EventMembershipReader
from app.common.contracts.people import PersonReader
from app.common.events.outbox import EventOutbox
from app.core.config import get_settings
from app.core.database import SqlAlchemyUnitOfWork, get_db
from app.core.dependencies import (
    get_account_reader,
    get_block_reader,
    get_event_membership_reader,
    get_event_outbox,
    get_event_reader,
    get_person_reader,
)
from app.core.redis import get_redis
from app.modules.chats.application.use_cases.get_chat import GetChatUseCase
from app.modules.chats.application.use_cases.get_chat_by_event import GetChatByEventUseCase
from app.modules.chats.application.use_cases.list_chat_messages import ListChatMessagesUseCase
from app.modules.chats.application.use_cases.send_message import (
    SendMessageUseCase,
    SendRateLimit,
)
from app.modules.chats.application.use_cases.update_read_marker import UpdateReadMarkerUseCase
from app.modules.chats.domain.interfaces.stores import ChatRealtimeStore
from app.modules.chats.infrastructure.persistence.sqlalchemy_chat_message_repository import (
    SqlAlchemyChatMessageRepository,
)
from app.modules.chats.infrastructure.persistence.sqlalchemy_repositories import (
    SqlAlchemyChatRepository,
)
from app.modules.chats.infrastructure.redis.redis_chat_realtime_store import (
    RedisChatRealtimeStore,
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


def get_chat_realtime_store(redis: Redis = Depends(get_redis)) -> ChatRealtimeStore:
    return RedisChatRealtimeStore(redis)


def send_message_use_case(
    session: AsyncSession = Depends(get_db),
    memberships: EventMembershipReader = Depends(get_event_membership_reader),
    blocks: BlockReader = Depends(get_block_reader),
    people: PersonReader = Depends(get_person_reader),
    realtime: ChatRealtimeStore = Depends(get_chat_realtime_store),
    outbox: EventOutbox = Depends(get_event_outbox),
) -> SendMessageUseCase:
    settings = get_settings()
    return SendMessageUseCase(
        SqlAlchemyChatRepository(session),
        memberships,
        blocks,
        people,
        realtime,
        outbox,
        SqlAlchemyUnitOfWork(session),
        SendRateLimit(
            limit=settings.chat_messages_per_minute,
            window=timedelta(minutes=1),
            pause=timedelta(seconds=settings.chat_rate_pause_seconds),
        ),
    )


SendMessageUseCaseDep = Annotated[SendMessageUseCase, Depends(send_message_use_case)]


def update_read_marker_use_case(
    session: AsyncSession = Depends(get_db),
    memberships: EventMembershipReader = Depends(get_event_membership_reader),
    blocks: BlockReader = Depends(get_block_reader),
    realtime: ChatRealtimeStore = Depends(get_chat_realtime_store),
    outbox: EventOutbox = Depends(get_event_outbox),
    accounts: AccountReader = Depends(get_account_reader),
) -> UpdateReadMarkerUseCase:
    return UpdateReadMarkerUseCase(
        SqlAlchemyChatRepository(session),
        SqlAlchemyChatMessageRepository(session),
        memberships,
        blocks,
        realtime,
        outbox,
        SqlAlchemyUnitOfWork(session),
        accounts,
    )


UpdateReadMarkerUseCaseDep = Annotated[
    UpdateReadMarkerUseCase, Depends(update_read_marker_use_case)
]


def get_list_chat_messages_use_case(
    session: AsyncSession = Depends(get_db),
    memberships: EventMembershipReader = Depends(get_event_membership_reader),
    blocks: BlockReader = Depends(get_block_reader),
    people: PersonReader = Depends(get_person_reader),
) -> ListChatMessagesUseCase:
    return ListChatMessagesUseCase(
        SqlAlchemyChatRepository(session),
        SqlAlchemyChatMessageRepository(session),
        memberships,
        blocks,
        people,
    )


ListChatMessagesUseCaseDep = Annotated[
    ListChatMessagesUseCase, Depends(get_list_chat_messages_use_case)
]
