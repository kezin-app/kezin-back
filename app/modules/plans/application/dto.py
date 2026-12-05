from collections.abc import Callable
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.clock import Clock
from app.common.contracts.accounts import AccountReader
from app.common.contracts.event_facts import EventReader, EventRefValue
from app.common.contracts.event_membership import EventMembershipReader
from app.common.contracts.media import MediaImageValue
from app.common.events.outbox import EventOutbox
from app.common.pagination.schemas import PaginationMeta, SortingMethod
from app.modules.plans.domain.enums import (
    PlanItemRole,
    PlanNextAction,
    PlanOrganizerCheckOff,
    PlanParticipationStatus,
    PlanSection,
)
from app.modules.plans.domain.interfaces.repositories import (
    PlanItemRepository,
    PlanReminderRepository,
)


@dataclass(frozen=True)
class PlansDeps:
    """Everything the module's subscribers and jobs need, built once in
    `app/core/dependencies.py` (`build_plans_deps`). Repositories and readers are per session, so
    each is a factory over the session of the delivery or the job run. A story that needs another
    factory (the reminder repository of story 18-5) appends a field here and its binding there."""

    items_for: Callable[[AsyncSession], PlanItemRepository]
    accounts_for: Callable[[AsyncSession], AccountReader]
    events_for: Callable[[AsyncSession], EventReader]
    memberships_for: Callable[[AsyncSession], EventMembershipReader]
    outbox_for: Callable[[AsyncSession], EventOutbox]
    clock: Clock
    # Story 18-5: the reminder schedule.
    reminders_for: Callable[[AsyncSession], PlanReminderRepository]


# Story 18-4: the My events list (`plans_list_my_events`).


@dataclass(frozen=True)
class MyEventsQuery:
    """The query of `plans_list_my_events`; `sorting_method` None means the section default
    (upcoming ascending, past descending, D-PLN-60)."""

    section: PlanSection
    page_number: int
    limit: int
    sort_key: str
    sorting_method: SortingMethod | None


@dataclass(frozen=True)
class PlanChatEntryDto:
    chat_id: UUID
    unread_count: int | None  # None for a read-only chat (BRQ-09 R3)
    read_only: bool


@dataclass(frozen=True)
class PlanItemDto:
    event: EventRefValue
    cover: MediaImageValue | None
    place_name: str | None
    role: PlanItemRole
    participation_status: PlanParticipationStatus | None
    waitlist_position: int | None
    organizer_check_off: PlanOrganizerCheckOff | None
    next_action: PlanNextAction
    cancellation_reason: str | None
    chat: PlanChatEntryDto | None


@dataclass(frozen=True)
class PlanItemPageDto:
    items: tuple[PlanItemDto, ...]
    pagination: PaginationMeta


# Story 18-7: the My events tab badge.


@dataclass(frozen=True)
class PlanBadgeDto:
    unread_chat_messages: int
