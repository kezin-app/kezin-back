from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.clock import utc_now
from app.common.contracts.attendance_records import AttendanceRecordReader
from app.common.contracts.chat_unread import ChatUnreadReader
from app.common.contracts.event_facts import EventReader
from app.common.contracts.event_membership import EventMembershipReader
from app.core.database import get_db
from app.core.dependencies import (
    get_attendance_record_reader,
    get_chat_unread_reader,
    get_event_membership_reader,
    get_event_reader,
)
from app.modules.plans.application.use_cases.get_badge import GetBadgeUseCase
from app.modules.plans.application.use_cases.list_my_events import ListMyEventsUseCase
from app.modules.plans.infrastructure.persistence.sqlalchemy_plan_item_repository import (
    SqlAlchemyPlanItemRepository,
)


def list_my_events_use_case(
    session: AsyncSession = Depends(get_db),
    events: EventReader = Depends(get_event_reader),
    memberships: EventMembershipReader = Depends(get_event_membership_reader),
    attendance: AttendanceRecordReader = Depends(get_attendance_record_reader),
    chats: ChatUnreadReader = Depends(get_chat_unread_reader),
) -> ListMyEventsUseCase:
    return ListMyEventsUseCase(
        SqlAlchemyPlanItemRepository(session), events, memberships, attendance, chats, utc_now
    )


ListMyEventsUseCaseDep = Annotated[ListMyEventsUseCase, Depends(list_my_events_use_case)]


def get_badge_use_case(
    session: AsyncSession = Depends(get_db),
    events: EventReader = Depends(get_event_reader),
    memberships: EventMembershipReader = Depends(get_event_membership_reader),
    chats: ChatUnreadReader = Depends(get_chat_unread_reader),
) -> GetBadgeUseCase:
    return GetBadgeUseCase(
        SqlAlchemyPlanItemRepository(session), events, memberships, chats, utc_now
    )


GetBadgeUseCaseDep = Annotated[GetBadgeUseCase, Depends(get_badge_use_case)]
