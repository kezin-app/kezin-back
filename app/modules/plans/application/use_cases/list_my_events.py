import logging
from collections.abc import Iterable, Mapping, Sequence
from datetime import datetime
from uuid import UUID

from app.common.clock import Clock
from app.common.contracts.attendance_records import AttendanceRecordReader, RecordingStatus
from app.common.contracts.chat_unread import ChatState, ChatUnreadInfo, ChatUnreadReader
from app.common.contracts.event_facts import EventReader, EventViewerSummary
from app.common.contracts.event_membership import (
    EventMembershipReader,
    UserEventRelation,
    ViewerRelation,
)
from app.common.pagination.exceptions import InvalidSortKeyError
from app.common.pagination.schemas import SortingMethod
from app.common.pagination.utils import build_pagination_meta
from app.modules.plans.application.dto import (
    MyEventsQuery,
    PlanChatEntryDto,
    PlanItemDto,
    PlanItemPageDto,
)
from app.modules.plans.domain.entities import PlanItem
from app.modules.plans.domain.enums import (
    PlanItemRelation,
    PlanItemRole,
    PlanParticipationStatus,
    PlanSection,
)
from app.modules.plans.domain.interfaces.repositories import PlanItemRepository
from app.modules.plans.domain.rules.item_status import (
    may_open_chat,
    organizer_check_off,
    organizer_next_action,
    participant_next_action,
    past_participant_status,
    upcoming_participant_status,
)

SORT_KEY = "start_at"

logger = logging.getLogger(__name__)


class ListMyEventsUseCase:
    """`plans_list_my_events` (BRQ-08 S1 steps 1-4, A2, A3, A9, A10, R1, R2, R5, AC1, AC2, AC3,
    AC10, AC12, AC13; BRQ-12 S6).

    Pages the caller's items of one section by `start_at`, then reads the live values of the page
    with one batch call per port: summaries (title, state, times, cover, member-only place text,
    cancellation reason), relations (status, waitlist position, confirmation), recording statuses
    and own records, and chat unread counts. Confirmations are read live, never stored (D-PLN-1).
    The clock is read once. Read only.
    """

    def __init__(
        self,
        items: PlanItemRepository,
        events: EventReader,
        memberships: EventMembershipReader,
        attendance: AttendanceRecordReader,
        chats: ChatUnreadReader,
        clock: Clock,
    ) -> None:
        self._items = items
        self._events = events
        self._memberships = memberships
        self._attendance = attendance
        self._chats = chats
        self._clock = clock

    async def execute(self, user_id: UUID, query: MyEventsQuery, language: str) -> PlanItemPageDto:
        if query.sort_key != SORT_KEY:
            raise InvalidSortKeyError(query.sort_key, [SORT_KEY])
        descending = (
            query.sorting_method is SortingMethod.DESC
            if query.sorting_method is not None
            else query.section is PlanSection.PAST
        )
        now = self._clock()
        items, total = await self._items.list_for_user(
            user_id,
            query.section,
            now,
            descending=descending,
            offset=(query.page_number - 1) * query.limit,
            limit=query.limit,
        )
        pagination = build_pagination_meta(
            page=query.page_number, limit=query.limit, total_items=total
        )
        if not items:
            return PlanItemPageDto(items=(), pagination=pagination)

        summaries = await self._events.get_viewer_summaries(
            _unique(item.event_id for item in items), user_id, language
        )
        listed = [item for item in items if item.event_id in summaries]
        if len(listed) < len(items):
            logger.warning(
                "plans_list_my_events_unknown_events",
                extra={"code": "EVENT_NOT_FOUND", "count": len(items) - len(listed)},
            )
        page = _Page(query.section, listed, summaries)
        relations = await self._relations(user_id, page.participant_event_ids())
        page.relations = relations
        records = await self._user_records(user_id, page.record_event_ids())
        recordings = await self._recording_statuses(page.recording_event_ids())
        unread = await self._unread(user_id, page.chat_event_ids())
        return PlanItemPageDto(
            items=tuple(
                page.build(item, now, records=records, recordings=recordings, unread=unread)
                for item in listed
            ),
            pagination=pagination,
        )

    async def _relations(
        self, user_id: UUID, event_ids: Sequence[UUID]
    ) -> Mapping[UUID, UserEventRelation]:
        if not event_ids:
            return {}
        return await self._memberships.get_user_relations(user_id, event_ids)

    async def _user_records(self, user_id: UUID, event_ids: Sequence[UUID]) -> Mapping[UUID, bool]:
        if not event_ids:
            return {}
        return await self._attendance.get_user_records(user_id, event_ids)

    async def _recording_statuses(
        self, event_ids: Sequence[UUID]
    ) -> Mapping[UUID, RecordingStatus]:
        if not event_ids:
            return {}
        return await self._attendance.get_recording_statuses(event_ids)

    async def _unread(
        self, user_id: UUID, event_ids: Sequence[UUID]
    ) -> Mapping[UUID, ChatUnreadInfo]:
        if not event_ids:
            return {}
        return await self._chats.get_unread(user_id, event_ids)


class _Page:
    """The items of one page with the values already read; decides which events each later port
    call needs, so every port is called once for the page."""

    def __init__(
        self,
        section: PlanSection,
        items: Sequence[PlanItem],
        summaries: Mapping[UUID, EventViewerSummary],
    ) -> None:
        self.section = section
        self.items = items
        self.summaries = summaries
        self.relations: Mapping[UUID, UserEventRelation] = {}

    def participant_event_ids(self) -> list[UUID]:
        return _unique(
            item.event_id for item in self.items if item.role is PlanItemRole.PARTICIPANT
        )

    def is_going(self, item: PlanItem) -> bool:
        if item.role is not PlanItemRole.PARTICIPANT:
            return False
        if self.section is PlanSection.PAST:
            return True  # past lists participations only (D-PLN-41)
        relation = self.relations.get(item.event_id)
        if relation is not None:
            # participations is the source: a live `none` (left, removed) never opens the chat
            # or offers an action, whatever the projection still holds (D-PLN-42)
            return relation.relation is ViewerRelation.GOING
        return item.relation is PlanItemRelation.GOING

    def upcoming_status(self, item: PlanItem) -> PlanParticipationStatus:
        relation = self.relations.get(item.event_id)
        return upcoming_participant_status(
            item.relation, None if relation is None else relation.relation
        )

    def record_event_ids(self) -> list[UUID]:
        return _unique(item.event_id for item in self.items if self.is_going(item))

    def recording_event_ids(self) -> list[UUID]:
        if self.section is not PlanSection.PAST:
            return []
        return _unique(item.event_id for item in self.items)

    def chat_event_ids(self) -> list[UUID]:
        return _unique(item.event_id for item in self.items if self.may_open_chat(item))

    def may_open_chat(self, item: PlanItem) -> bool:
        return may_open_chat(
            is_organizer=item.role is PlanItemRole.ORGANIZER,
            is_going=self.is_going(item),
            state=self.summaries[item.event_id].ref.state,
        )

    def build(
        self,
        item: PlanItem,
        now: datetime,
        *,
        records: Mapping[UUID, bool],
        recordings: Mapping[UUID, RecordingStatus],
        unread: Mapping[UUID, ChatUnreadInfo],
    ) -> PlanItemDto:
        summary = self.summaries[item.event_id]
        ref = summary.ref
        past = self.section is PlanSection.PAST
        recording = recordings.get(item.event_id)
        has_record = records.get(item.event_id, False)
        status: PlanParticipationStatus | None = None
        position: int | None = None
        if item.role is PlanItemRole.ORGANIZER:
            next_action = organizer_next_action(
                now, state=ref.state, start_at=ref.start_at, end_at=ref.end_at
            )
            check_off = organizer_check_off(ref.state, recording) if past else None
        else:
            relation = self.relations.get(item.event_id)
            check_off = None
            if past:
                status = past_participant_status(recording, has_record)
            else:
                status = self.upcoming_status(item)
                if (
                    status is PlanParticipationStatus.WAITLISTED
                    and relation is not None
                    and relation.relation is ViewerRelation.WAITLISTED
                ):
                    position = _position(relation.waitlist_position)
            next_action = participant_next_action(
                now,
                state=ref.state,
                start_at=ref.start_at,
                end_at=ref.end_at,
                is_going=self.is_going(item),
                confirmation=None if relation is None else relation.confirmation,
                has_own_record=has_record,
            )
        return PlanItemDto(
            event=ref,
            cover=summary.cover,
            place_name=summary.place_text,
            role=item.role,
            participation_status=status,
            waitlist_position=position,
            organizer_check_off=check_off,
            next_action=next_action,
            cancellation_reason=summary.cancellation_reason,
            chat=_chat_entry(unread.get(item.event_id)) if self.may_open_chat(item) else None,
        )


def _chat_entry(info: ChatUnreadInfo | None) -> PlanChatEntryDto | None:
    if info is None:
        return None
    read_only = info.state is ChatState.READ_ONLY
    return PlanChatEntryDto(
        chat_id=info.chat_id,
        unread_count=None if read_only else info.unread_count,
        read_only=read_only,
    )


def _position(value: int | None) -> int | None:
    """A waitlist position is 1 or more (`PlanItem.waitlist_position`); anything else is not
    shown rather than failing the page."""
    return value if value is not None and value >= 1 else None


def _unique(event_ids: Iterable[UUID]) -> list[UUID]:
    return list(dict.fromkeys(event_ids))
