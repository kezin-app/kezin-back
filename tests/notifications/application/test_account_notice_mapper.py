from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from app.modules.notifications.application.mappers.account_notice_mapper import (
    deletion_confirmed_draft,
    export_expired_draft,
    export_ready_draft,
    new_sign_in_draft,
    signed_out_elsewhere_draft,
)
from app.modules.notifications.domain.entities import NotificationTarget
from app.modules.notifications.domain.enums import (
    NotificationTargetType,
    NotificationType,
    NotificationVariant,
)

USER = uuid4()
SOURCE = uuid4()
AT = datetime(2026, 12, 5, 9, 0, tzinfo=UTC)


def _session_created(**changes: Any) -> dict[str, Any]:
    return {
        "user_id": str(USER),
        "session_id": str(uuid4()),
        "kind": "app",
        "platform": "ios",
        "scope": "full",
        "created_at": AT.isoformat(),
    } | changes


def test_an_app_sign_in_is_n13_new_sign_in_skipping_the_new_session() -> None:
    payload = _session_created()

    draft = new_sign_in_draft(payload, SOURCE)

    assert draft is not None
    assert draft.recipient_ids == (USER,)
    assert (draft.type, draft.variant) == (
        NotificationType.ACCOUNT_SECURITY,
        NotificationVariant.NEW_SIGN_IN,
    )
    assert draft.params == {"platform": "ios"}
    assert draft.target == NotificationTarget(type=NotificationTargetType.SETTINGS)
    assert draft.excluded_session_id == UUID(payload["session_id"])
    assert draft.source_outbox_id == SOURCE


def test_a_staff_sign_in_is_not_announced_and_an_unknown_platform_is_left_out() -> None:
    assert new_sign_in_draft(_session_created(kind="staff"), SOURCE) is None
    draft = new_sign_in_draft(_session_created(platform="desktop"), SOURCE)
    assert draft is not None and draft.params == {}


def test_a_session_revoked_by_the_user_is_n13_signed_out_elsewhere() -> None:
    payload = {
        "user_id": str(USER),
        "session_id": str(uuid4()),
        "revoked_by_session_id": str(uuid4()),
        "reason": "revoked_by_user",
        "at": AT.isoformat(),
    }

    draft = signed_out_elsewhere_draft(payload, SOURCE)

    assert draft is not None
    assert draft.variant is NotificationVariant.SIGNED_OUT_ELSEWHERE
    assert draft.excluded_session_id is None
    assert signed_out_elsewhere_draft(payload | {"reason": "sign_out"}, SOURCE) is None


def test_a_deletion_request_is_n13_deletion_confirmed() -> None:
    draft = deletion_confirmed_draft(
        {
            "user_id": str(USER),
            "requested_at": AT.isoformat(),
            "scheduled_for": "2026-12-26",
            "reason": "user",
        },
        SOURCE,
    )

    assert (draft.type, draft.variant) == (
        NotificationType.ACCOUNT_SECURITY,
        NotificationVariant.DELETION_CONFIRMED,
    )
    assert draft.params == {}
    assert draft.target.type is NotificationTargetType.SETTINGS


def test_an_export_ready_and_expired_are_n14_on_the_request() -> None:
    request_id = uuid4()
    base = {"export_id": str(request_id), "request_id": str(request_id), "user_id": str(USER)}

    ready = export_ready_draft(
        base | {"ready_at": AT.isoformat(), "link_expires_at": "2026-12-12T09:00:00+00:00"},
        SOURCE,
    )
    expired = export_expired_draft(base | {"at": AT.isoformat()}, SOURCE)

    target = NotificationTarget(type=NotificationTargetType.REQUEST, request_id=request_id)
    assert (ready.type, ready.variant, ready.target) == (
        NotificationType.DATA_EXPORT,
        NotificationVariant.READY,
        target,
    )
    assert ready.params == {"link_expires_at": datetime(2026, 12, 12, 9, 0, tzinfo=UTC)}
    assert (expired.variant, expired.target, expired.params) == (
        NotificationVariant.EXPIRED,
        target,
        {},
    )
