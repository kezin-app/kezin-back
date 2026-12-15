"""Event subscribers requests declares (`requests.md` §6.2). The composition root builds them and
lists them in `build_subscribers()`. Delivery is deduplicated by the platform inbox; every one
drops the events of an erased user first. Names are `requests.<reaction>`."""

import logging
from collections.abc import Callable, Mapping
from typing import Any, Final

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts import participations_events as participations
from app.common.contracts import reports_events as reports
from app.common.contracts import users_events as users
from app.common.contracts.accounts import AccountReader
from app.common.contracts.event_facts import EventReader
from app.common.events.envelope import EventEnvelope
from app.common.events.subscriber import Subscriber
from app.modules.requests.application.dto import SourceEventDto
from app.modules.requests.application.mappers.payload_mapper import (
    date_of,
    optional_str_of,
    optional_time_of,
    optional_uuid_of,
    time_of,
    uuid_of,
)
from app.modules.requests.application.use_cases.erase_user_requests import (
    EraseUserRequestsUseCase,
)
from app.modules.requests.application.use_cases.project_case import CaseFacts, ProjectCaseUseCase
from app.modules.requests.application.use_cases.project_export import ProjectExportUseCase
from app.modules.requests.application.use_cases.project_join_request import (
    ProjectJoinRequestUseCase,
)
from app.modules.requests.application.use_cases.project_moderation_decision import (
    ProjectModerationDecisionUseCase,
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


def _case_facts(p: Mapping[str, Any], at_key: str) -> CaseFacts:
    return CaseFacts(
        case_id=uuid_of(p, "case_id"),
        case_number=str(p["case_number"]),
        kind=str(p["kind"]),
        reporter_user_id=optional_uuid_of(p, "reporter_user_id"),
        status=str(p["status"]),
        occurred_at=time_of(p, at_key),
        target_type=optional_str_of(p, "target_type"),
        target_id=optional_uuid_of(p, "target_id"),
        target_title=optional_str_of(p, "target_title"),
        category=optional_str_of(p, "category"),
        due_at=optional_time_of(p, "due_at"),
        appeal_subject_type=optional_str_of(p, "appeal_subject_type"),
        appeal_subject_id=optional_uuid_of(p, "appeal_subject_id"),
        outcome=optional_str_of(p, "outcome"),
        appeal_outcome=optional_str_of(p, "appeal_outcome"),
        appeal_until=optional_time_of(p, "appeal_until"),
    )


class _ReportsSubscriber(Subscriber):
    """One reaction to one reports event (requests-design.md §Case projection)."""

    def __init__(
        self,
        *,
        name: str,
        event_name: str,
        event_version: int,
        projection_for: ProjectionFor,
        accounts_for: AccountsFor,
        events_for: EventsFor,
    ) -> None:
        self.name = name
        self.event_name = event_name
        self.event_version = event_version
        self._projection_for = projection_for
        self._accounts_for = accounts_for
        self._events_for = events_for

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        p = event.payload
        source = SourceEventDto(event.outbox_id, event.aggregate_seq, event.occurred_at)
        projection = self._projection_for(session)
        accounts = self._accounts_for(session)
        name = self.event_name
        if name == reports.CASE_CREATED:
            await ProjectCaseUseCase(projection, accounts).case_created(
                source, _case_facts(p, "created_at")
            )
        elif name == reports.CASE_STATUS_CHANGED:
            await ProjectCaseUseCase(projection, accounts).case_status_changed(
                source, _case_facts(p, "occurred_at")
            )
        elif name == reports.AUTOMATED_DECISION_LIFTED:
            await ProjectCaseUseCase(projection, accounts).automated_decision_lifted(
                source,
                automated_decision_id=uuid_of(p, "automated_decision_id"),
                user_id=uuid_of(p, "user_id"),
                lift_reason=str(p["lift_reason"]),
                lifted_at=time_of(p, "lifted_at"),
            )
        else:
            decisions = ProjectModerationDecisionUseCase(
                projection, accounts, self._events_for(session)
            )
            if name == reports.MODERATION_ACTION_APPLIED:
                await decisions.applied(
                    source,
                    action_id=uuid_of(p, "action_id"),
                    case_id=optional_uuid_of(p, "case_id"),
                    subject_user_id=optional_uuid_of(p, "subject_user_id"),
                    target_type=str(p["target_type"]),
                    target_id=uuid_of(p, "target_id"),
                    rule_code=optional_str_of(p, "rule_code"),
                    appeal_until=optional_time_of(p, "appeal_until"),
                    occurred_at=time_of(p, "occurred_at"),
                )
            else:
                await decisions.reverted(
                    source,
                    reverted_action_id=uuid_of(p, "reverted_action_id"),
                    subject_user_id=optional_uuid_of(p, "subject_user_id"),
                    lift_reason=str(p["lift_reason"]),
                    occurred_at=time_of(p, "occurred_at"),
                )


_REPORTS_EVENTS: Final = (
    ("project_case_created", reports.CASE_CREATED, reports.CASE_CREATED_VERSION),
    (
        "project_case_status_changed",
        reports.CASE_STATUS_CHANGED,
        reports.CASE_STATUS_CHANGED_VERSION,
    ),
    (
        "project_moderation_action_applied",
        reports.MODERATION_ACTION_APPLIED,
        reports.MODERATION_ACTION_APPLIED_VERSION,
    ),
    (
        "project_moderation_action_reverted",
        reports.MODERATION_ACTION_REVERTED,
        reports.MODERATION_ACTION_REVERTED_VERSION,
    ),
    (
        "note_automated_decision_lifted",
        reports.AUTOMATED_DECISION_LIFTED,
        reports.AUTOMATED_DECISION_LIFTED_VERSION,
    ),
)


def reports_subscribers(
    projection_for: ProjectionFor, accounts_for: AccountsFor, events_for: EventsFor
) -> tuple[Subscriber, ...]:
    return tuple(
        _ReportsSubscriber(
            name=f"requests.{name}",
            event_name=event_name,
            event_version=version,
            projection_for=projection_for,
            accounts_for=accounts_for,
            events_for=events_for,
        )
        for name, event_name, version in _REPORTS_EVENTS
    )


class _EraseUserRequestsSubscriber(Subscriber):
    """`users.user.deleted` v2 and `users.user.merged` v1: the account's rows go (BRQ-02 R13;
    Decision Q-AUTH-1). For a merge, `user_id` is the provisional account. These two do not
    check `filter_erased`: they are the erasure."""

    def __init__(
        self, *, name: str, event_name: str, event_version: int, projection_for: ProjectionFor
    ) -> None:
        self.name = name
        self.event_name = event_name
        self.event_version = event_version
        self._projection_for = projection_for

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        user_id = uuid_of(event.payload, "user_id")
        deleted = await EraseUserRequestsUseCase(self._projection_for(session)).execute(user_id)
        logger.info(
            "requests_user_rows_deleted event=%s user_id=%s outbox_id=%s deleted=%s",
            self.event_name,
            user_id,
            event.outbox_id,
            deleted,
        )


def lifecycle_subscribers(projection_for: ProjectionFor) -> tuple[Subscriber, ...]:
    return (
        _EraseUserRequestsSubscriber(
            name="requests.erase_on_user_deleted",
            event_name=users.USER_DELETED,
            event_version=users.USER_DELETED_VERSION,
            projection_for=projection_for,
        ),
        _EraseUserRequestsSubscriber(
            name="requests.erase_on_user_merged",
            event_name=users.USER_MERGED,
            event_version=users.USER_MERGED_VERSION,
            projection_for=projection_for,
        ),
    )
