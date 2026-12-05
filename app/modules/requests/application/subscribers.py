"""Event subscribers requests declares (`requests.md` §6.2). The composition root builds them and
lists them in `build_subscribers()`. Delivery is deduplicated by the platform inbox; every one
drops the events of an erased user first. Names are `requests.<reaction>`."""

import logging
from collections.abc import Callable
from typing import Final

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts import participations_events as participations
from app.common.contracts import users_events as users
from app.common.contracts.accounts import AccountReader
from app.common.contracts.event_facts import EventReader
from app.common.events.envelope import EventEnvelope
from app.common.events.subscriber import Subscriber
from app.modules.requests.application.dto import SourceEventDto
from app.modules.requests.application.mappers.join_request_event_mapper import (
    date_of,
    optional_uuid_of,
    time_of,
    uuid_of,
)
from app.modules.requests.application.use_cases.project_export import ProjectExportUseCase
from app.modules.requests.application.use_cases.project_join_request import (
    ProjectJoinRequestUseCase,
)
from app.modules.requests.domain.enums import StatusDetail
from app.modules.requests.domain.interfaces.repositories import RequestProjectionRepository

logger = logging.getLogger(__name__)

ProjectionFor = Callable[[AsyncSession], RequestProjectionRepository]
AccountsFor = Callable[[AsyncSession], AccountReader]
EventsFor = Callable[[AsyncSession], EventReader]


class _JoinRequestSubscriber(Subscriber):
    """One reaction to one participations event; `kind` selects the payload fields."""

    def __init__(
        self,
        *,
        name: str,
        event_name: str,
        event_version: int,
        kind: str,
        projection_for: ProjectionFor,
        accounts_for: AccountsFor,
        events_for: EventsFor,
    ) -> None:
        self.name = name
        self.event_name = event_name
        self.event_version = event_version
        self._kind = kind
        self._projection_for = projection_for
        self._accounts_for = accounts_for
        self._events_for = events_for

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        p = event.payload
        source = SourceEventDto(event.outbox_id, event.aggregate_seq, event.occurred_at)
        use_case = ProjectJoinRequestUseCase(
            self._projection_for(session),
            self._accounts_for(session),
            self._events_for(session),
        )
        kind = self._kind
        if kind in ("promoted", "closed"):
            request_id = optional_uuid_of(p, "request_id")
            if request_id is None:
                return
            await use_case.apply(
                source,
                request_id=request_id,
                user_id=uuid_of(p, "user_id"),
                event_id=uuid_of(p, "event_id"),
                detail=StatusDetail.APPROVED if kind == "promoted" else StatusDetail.EXPIRED,
                at=time_of(p, "promoted_at" if kind == "promoted" else "closed_at"),
                reason=None if kind == "promoted" else str(p.get("reason")),
                by_waitlist_event=True,
            )
            return
        detail, time_key = _JOIN_REQUEST_KINDS[kind]
        if kind == "approved":
            detail = (
                StatusDetail.APPROVED_WAITLISTED
                if p.get("outcome") == "waitlisted"
                else StatusDetail.APPROVED
            )
        await use_case.apply(
            source,
            request_id=uuid_of(p, "request_id"),
            user_id=uuid_of(p, "requester_id"),
            event_id=uuid_of(p, "event_id"),
            detail=detail,
            at=time_of(p, time_key),
            event_title=p.get("event_title"),
            reason=str(p["reason"]) if kind == "expired" else None,
        )


_JOIN_REQUEST_KINDS: Final = {
    "created": (StatusDetail.PENDING, "created_at"),
    "approved": (StatusDetail.APPROVED, "decided_at"),
    "declined": (StatusDetail.DECLINED, "decided_at"),
    "cancelled": (StatusDetail.CANCELLED, "cancelled_at"),
    "expired": (StatusDetail.EXPIRED, "expired_at"),
}

_JOIN_REQUEST_EVENTS: Final = (
    (
        "project_join_request_created",
        participations.JOIN_REQUEST_CREATED,
        participations.JOIN_REQUEST_CREATED_VERSION,
        "created",
    ),
    (
        "project_join_request_approved",
        participations.JOIN_REQUEST_APPROVED,
        participations.JOIN_REQUEST_APPROVED_VERSION,
        "approved",
    ),
    (
        "project_join_request_declined",
        participations.JOIN_REQUEST_DECLINED,
        participations.JOIN_REQUEST_DECLINED_VERSION,
        "declined",
    ),
    (
        "project_join_request_cancelled",
        participations.JOIN_REQUEST_CANCELLED,
        participations.JOIN_REQUEST_CANCELLED_VERSION,
        "cancelled",
    ),
    (
        "project_join_request_expired",
        participations.JOIN_REQUEST_EXPIRED,
        participations.JOIN_REQUEST_EXPIRED_VERSION,
        "expired",
    ),
    (
        "project_waitlist_promoted",
        participations.WAITLIST_PROMOTED,
        participations.WAITLIST_PROMOTED_VERSION,
        "promoted",
    ),
    (
        "project_waitlist_closed",
        participations.WAITLIST_CLOSED,
        participations.WAITLIST_CLOSED_VERSION,
        "closed",
    ),
)


def join_request_subscribers(
    projection_for: ProjectionFor, accounts_for: AccountsFor, events_for: EventsFor
) -> tuple[Subscriber, ...]:
    return tuple(
        _JoinRequestSubscriber(
            name=f"requests.{name}",
            event_name=event_name,
            event_version=version,
            kind=kind,
            projection_for=projection_for,
            accounts_for=accounts_for,
            events_for=events_for,
        )
        for name, event_name, version, kind in _JOIN_REQUEST_EVENTS
    )


class _ExportSubscriber(Subscriber):
    """One reaction to one users export event (requests-design.md §Export projection)."""

    def __init__(
        self,
        *,
        name: str,
        event_name: str,
        event_version: int,
        detail: StatusDetail,
        projection_for: ProjectionFor,
        accounts_for: AccountsFor,
    ) -> None:
        self.name = name
        self.event_name = event_name
        self.event_version = event_version
        self._detail = detail
        self._projection_for = projection_for
        self._accounts_for = accounts_for

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        p = event.payload
        source = SourceEventDto(event.outbox_id, event.aggregate_seq, event.occurred_at)
        use_case = ProjectExportUseCase(self._projection_for(session), self._accounts_for(session))
        detail = self._detail
        await use_case.apply(
            source,
            export_id=uuid_of(p, "export_id"),
            user_id=uuid_of(p, "user_id"),
            detail=detail,
            at=time_of(p, _EXPORT_TIME_KEYS[detail]),
            due_on=date_of(p, "due_on") if detail is StatusDetail.PREPARING else None,
            link_expires_at=time_of(p, "link_expires_at") if detail is StatusDetail.READY else None,
        )


_EXPORT_TIME_KEYS: Final = {
    StatusDetail.PREPARING: "requested_at",
    StatusDetail.READY: "ready_at",
    StatusDetail.EXPIRED: "at",
}

_EXPORT_EVENTS: Final = (
    (
        "project_export_requested",
        users.EXPORT_REQUESTED,
        users.EXPORT_REQUESTED_VERSION,
        StatusDetail.PREPARING,
    ),
    ("project_export_ready", users.EXPORT_READY, users.EXPORT_READY_VERSION, StatusDetail.READY),
    (
        "project_export_expired",
        users.EXPORT_EXPIRED,
        users.EXPORT_EXPIRED_VERSION,
        StatusDetail.EXPIRED,
    ),
)


def export_subscribers(
    projection_for: ProjectionFor, accounts_for: AccountsFor
) -> tuple[Subscriber, ...]:
    return tuple(
        _ExportSubscriber(
            name=f"requests.{name}",
            event_name=event_name,
            event_version=version,
            detail=detail,
            projection_for=projection_for,
            accounts_for=accounts_for,
        )
        for name, event_name, version, detail in _EXPORT_EVENTS
    )
