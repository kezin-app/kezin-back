"""`ListAdminParticipationsUseCase` with in-memory doubles (story 15-12; BRQ-13 S3 step 2, R7):
the access entry comes before the read, a bad sort key is refused before any entry, a failed entry
stops the read, and the event reference comes from `EventReader`."""

import asyncio
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest

from app.common.authorization.enums import StaffRole
from app.common.contracts.event_facts import EventFacts
from app.common.exceptions.base import InvalidDependencyStateError
from app.common.pagination.exceptions import InvalidSortKeyError
from app.common.pagination.schemas import PaginationParams, SortingMethod
from app.modules.participations.application.dto import ListAdminParticipationsQuery
from app.modules.participations.application.use_cases.list_admin_participations import (
    ListAdminParticipationsUseCase,
)
from app.modules.participations.domain.entities import AdminParticipationRow
from app.modules.participations.domain.enums import AdminParticipationKind, JoinPath
from tests.users.admin_fakes import AuditSpy, audit_context, principal

NOW = datetime(2026, 12, 5, 9, 0, tzinfo=UTC)


def _facts(event_id: UUID) -> EventFacts:
    return EventFacts(
        event_id=event_id,
        organizer_id=uuid4(),
        type="public",
        state="published",
        title="Evening board games",
        category_id=uuid4(),
        city_id=uuid4(),
        start_at=NOW + timedelta(days=1),
        end_at=NOW + timedelta(days=1, hours=2),
        capacity=10,
        join_policy="open",
        restriction=None,
        place_id=None,
        place_name=None,
        location_text="Abay Ave 10",
        location_lat=43.2,
        location_lng=76.9,
        meeting_point_text=None,
        cover_media_id=None,
        cancelled_at=None,
        first_published_at=NOW,
        last_material_change_at=None,
        review_round=0,
    )


def _row(event_id: UUID) -> AdminParticipationRow:
    return AdminParticipationRow(
        id=uuid4(),
        kind=AdminParticipationKind.PARTICIPATION,
        event_id=event_id,
        status="left",
        join_path=JoinPath.OPEN,
        confirmed=False,
        late_withdrawal=True,
        via_reliability_restriction=False,
        end_reason=None,
        created_at=NOW,
        joined_at=NOW,
        left_at=NOW,
    )


class _Repository:
    def __init__(self, rows: Sequence[AdminParticipationRow]) -> None:
        self.rows = rows
        self.calls: list[dict[str, object]] = []

    async def list_user_page(
        self,
        user_id: UUID,
        kind: AdminParticipationKind | None,
        *,
        sort_key: str,
        sorting_method: SortingMethod,
        offset: int,
        limit: int,
    ) -> tuple[Sequence[AdminParticipationRow], int]:
        self.calls.append({"user_id": user_id, "kind": kind, "sort_key": sort_key})
        return self.rows, len(self.rows)


class _Events:
    def __init__(self, events: Sequence[EventFacts]) -> None:
        self._events = {event.event_id: event for event in events}

    async def get_events(self, event_ids: Sequence[UUID]) -> Mapping[UUID, EventFacts]:
        return {
            event_id: self._events[event_id] for event_id in event_ids if event_id in self._events
        }


def _query(user_id: UUID, sort_key: str = "created_at") -> ListAdminParticipationsQuery:
    return ListAdminParticipationsQuery(
        request=PaginationParams(
            page_number=1, limit=20, sorting_method=SortingMethod.DESC, sort_key=sort_key
        ),
        user_id=user_id,
        kind=None,
    )


def _use_case(
    repository: _Repository, events: _Events, spy: AuditSpy
) -> ListAdminParticipationsUseCase:
    return ListAdminParticipationsUseCase(repository, events, audit_context(spy))  # type: ignore[arg-type]


def test_the_access_is_logged_as_a_profile_view_and_rows_carry_the_event_reference() -> None:
    event = _facts(uuid4())
    user_id = uuid4()
    spy = AuditSpy()
    repository = _Repository([_row(event.event_id)])

    page = asyncio.run(
        _use_case(repository, _Events([event]), spy).execute(
            principal(StaffRole.SUPPORT), _query(user_id, "event_start_at")
        )
    )

    assert [(entry.access_kind, entry.object_type, entry.object_id) for entry in spy.accesses] == [
        ("profile_view", "user", user_id)
    ]
    assert spy.accesses[0].details == {"section": "participations"}
    assert repository.calls == [{"user_id": user_id, "kind": None, "sort_key": "event_start_at"}]
    assert page.items[0].event.title == event.title
    assert page.items[0].row.late_withdrawal is True
    assert page.pagination.total_items == 1


def test_an_unknown_sort_key_is_refused_before_any_entry_or_read() -> None:
    spy = AuditSpy()
    repository = _Repository([])

    with pytest.raises(InvalidSortKeyError):
        asyncio.run(
            _use_case(repository, _Events([]), spy).execute(
                principal(StaffRole.ADMIN), _query(uuid4(), "title")
            )
        )

    assert spy.accesses == []
    assert repository.calls == []


def test_a_failed_access_entry_stops_the_read() -> None:
    repository = _Repository([])

    with pytest.raises(RuntimeError):
        asyncio.run(
            _use_case(repository, _Events([]), AuditSpy(fail_access=True)).execute(
                principal(StaffRole.MODERATOR), _query(uuid4())
            )
        )

    assert repository.calls == []


def test_a_row_whose_event_is_missing_is_an_inconsistent_dependency() -> None:
    row = _row(uuid4())

    with pytest.raises(InvalidDependencyStateError):
        asyncio.run(
            _use_case(_Repository([row]), _Events([]), AuditSpy()).execute(
                principal(StaffRole.SUPER_ADMIN), _query(uuid4())
            )
        )


def test_an_unknown_user_is_an_empty_page() -> None:
    page = asyncio.run(
        _use_case(_Repository([]), _Events([]), AuditSpy()).execute(
            principal(StaffRole.SUPPORT), _query(uuid4())
        )
    )

    assert page.items == ()
    assert page.pagination.total_items == 0
