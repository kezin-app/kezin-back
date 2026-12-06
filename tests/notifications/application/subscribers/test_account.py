import asyncio
from dataclasses import replace
from typing import Any, cast
from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.events.envelope import EventEnvelope
from app.core.dependencies import build_event_registry, build_notification_deps
from app.modules.notifications.application.subscribers.account import build_account_subscribers
from app.modules.notifications.domain.enums import NotificationType, NotificationVariant
from tests.notifications.application.use_cases._account_doubles import NOW, Pipeline, Tokens

SESSION = cast(AsyncSession, object())


def _subscribers(pipeline: Pipeline) -> dict[str, Any]:
    deps = replace(build_notification_deps(build_event_registry()), **pipeline.deps_overrides())
    return {item.name: item for item in build_account_subscribers(deps)}


def _event(name: str, version: int, payload: dict[str, Any]) -> EventEnvelope:
    return EventEnvelope(
        outbox_id=uuid4(),
        name=name,
        version=version,
        occurred_at=NOW,
        aggregate_type=name.split(".")[1],
        aggregate_id=uuid4(),
        aggregate_seq=1,
        payload=payload,
    )


def _handle(pipeline: Pipeline, subscriber: str, event: EventEnvelope) -> None:
    asyncio.run(_subscribers(pipeline)[subscriber].handle(event, SESSION))


def test_the_reactions_have_stable_names_and_events() -> None:
    subscribers = _subscribers(Pipeline())

    assert {(item.name, item.event_name, item.event_version) for item in subscribers.values()} == {
        ("notifications.notify_new_sign_in", "auth.session.created", 1),
        ("notifications.apply_session_revoked", "auth.session.revoked", 1),
        ("notifications.notify_deletion_confirmed", "users.user.deletion_requested", 1),
        ("notifications.erase_on_user_deleted", "users.user.deleted", 2),
        ("notifications.erase_on_user_merged", "users.user.merged", 1),
        ("notifications.drop_marketing_on_consent_withdrawn", "users.consent.changed", 1),
        ("notifications.notify_export_ready", "users.export.ready", 1),
        ("notifications.notify_export_expired", "users.export.expired", 1),
    }


def _only_row(pipeline: Pipeline) -> tuple[UUID, NotificationType, NotificationVariant | None]:
    [row] = pipeline.notifications.rows.values()
    return row.user_id, row.type, row.variant


def test_a_sign_in_on_a_second_device_creates_n13() -> None:
    user, old_session, new_session = uuid4(), uuid4(), uuid4()
    pipeline = Pipeline(tokens=Tokens({old_session: user}))

    _handle(
        pipeline,
        "notifications.notify_new_sign_in",
        _event(
            "auth.session.created",
            1,
            {
                "user_id": str(user),
                "session_id": str(new_session),
                "kind": "app",
                "platform": "android",
                "scope": "full",
                "created_at": NOW.isoformat(),
            },
        ),
    )

    assert _only_row(pipeline) == (
        user,
        NotificationType.ACCOUNT_SECURITY,
        NotificationVariant.NEW_SIGN_IN,
    )


def test_a_revocation_deletes_the_token_and_a_user_revocation_notifies() -> None:
    user, revoked = uuid4(), uuid4()
    pipeline = Pipeline(tokens=Tokens({revoked: user}))
    payload = {
        "user_id": str(user),
        "session_id": str(revoked),
        "revoked_by_session_id": str(uuid4()),
        "reason": "revoked_by_user",
        "at": NOW.isoformat(),
    }

    _handle(
        pipeline, "notifications.apply_session_revoked", _event("auth.session.revoked", 1, payload)
    )

    assert pipeline.tokens.sessions == {}
    assert _only_row(pipeline)[2] is NotificationVariant.SIGNED_OUT_ELSEWHERE


def test_a_deletion_request_an_export_and_its_expiry_notify_the_user() -> None:
    user, export_id = uuid4(), uuid4()
    pipeline = Pipeline()
    export = {"export_id": str(export_id), "request_id": str(export_id), "user_id": str(user)}

    _handle(
        pipeline,
        "notifications.notify_deletion_confirmed",
        _event(
            "users.user.deletion_requested",
            1,
            {
                "user_id": str(user),
                "requested_at": NOW.isoformat(),
                "scheduled_for": "2026-12-26",
                "reason": "user",
            },
        ),
    )
    _handle(
        pipeline,
        "notifications.notify_export_ready",
        _event(
            "users.export.ready",
            1,
            export | {"ready_at": NOW.isoformat(), "link_expires_at": NOW.isoformat()},
        ),
    )
    _handle(
        pipeline,
        "notifications.notify_export_expired",
        _event("users.export.expired", 1, export | {"at": NOW.isoformat()}),
    )

    assert sorted(
        (str(row.type), str(row.variant)) for row in pipeline.notifications.rows.values()
    ) == [
        ("account_security", "deletion_confirmed"),
        ("data_export", "expired"),
        ("data_export", "ready"),
    ]


def test_an_erasure_and_a_merge_remove_the_users_rows() -> None:
    deleted, merged = uuid4(), uuid4()
    pipeline = Pipeline(tokens=Tokens({uuid4(): deleted, uuid4(): merged}))

    _handle(
        pipeline,
        "notifications.erase_on_user_deleted",
        _event(
            "users.user.deleted",
            2,
            {"user_id": str(deleted), "deleted_at": NOW.isoformat(), "held_scopes": []},
        ),
    )
    _handle(
        pipeline,
        "notifications.erase_on_user_merged",
        _event(
            "users.user.merged",
            1,
            {
                "user_id": str(merged),
                "merged_into_user_id": str(uuid4()),
                "merged_at": NOW.isoformat(),
            },
        ),
    )

    assert pipeline.tokens.sessions == {}


def test_a_consent_change_runs_the_marketing_drop() -> None:
    pipeline = Pipeline()

    _handle(
        pipeline,
        "notifications.drop_marketing_on_consent_withdrawn",
        _event(
            "users.consent.changed",
            1,
            {
                "user_id": str(uuid4()),
                "consent_type": "c5",
                "granted": False,
                "documents": [],
                "method": "settings",
                "at": NOW.isoformat(),
            },
        ),
    )

    assert pipeline.notifications.rows == {}
