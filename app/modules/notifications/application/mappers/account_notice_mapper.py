"""Builds the creation-pipeline draft of N13 and N14 from an auth or users event payload
(story 20-7; `notifications.md` §6.2, `_events.md`). Payload values arrive as JSON text. A
`None` result means the event creates no notification."""

from collections.abc import Mapping
from datetime import datetime
from typing import Any
from uuid import UUID

from app.modules.notifications.application.dto import NotificationDraft
from app.modules.notifications.domain.entities import NotificationTarget
from app.modules.notifications.domain.enums import (
    NotificationTargetType,
    NotificationType,
    NotificationVariant,
)
from app.modules.notifications.domain.rules.account_notices import (
    notifies_new_sign_in,
    notifies_signed_out_elsewhere,
)
from app.modules.notifications.domain.rules.params import LINK_EXPIRES_AT, PLATFORM, PLATFORMS

# BRQ-10 R1: N13 opens Settings, N14 the export in My requests (A10, AC12).
SETTINGS_TARGET = NotificationTarget(type=NotificationTargetType.SETTINGS)


def new_sign_in_draft(
    payload: Mapping[str, Any], source_outbox_id: UUID
) -> NotificationDraft | None:
    """`auth.session.created` -> N13 `new_sign_in` to the user, pushed to every device but the
    new session's."""
    if not notifies_new_sign_in(str(payload["kind"])):
        return None
    platform = str(payload.get("platform") or "")
    return _account_security(
        payload,
        NotificationVariant.NEW_SIGN_IN,
        source_outbox_id,
        params={PLATFORM: platform} if platform in PLATFORMS else {},
        excluded_session_id=UUID(str(payload["session_id"])),
    )


def signed_out_elsewhere_draft(
    payload: Mapping[str, Any], source_outbox_id: UUID
) -> NotificationDraft | None:
    """`auth.session.revoked` with reason `revoked_by_user` -> N13 `signed_out_elsewhere`."""
    if not notifies_signed_out_elsewhere(str(payload["reason"])):
        return None
    return _account_security(payload, NotificationVariant.SIGNED_OUT_ELSEWHERE, source_outbox_id)


def deletion_confirmed_draft(
    payload: Mapping[str, Any], source_outbox_id: UUID
) -> NotificationDraft:
    """`users.user.deletion_requested` -> N13 `deletion_confirmed` (BRQ-10 4.2)."""
    return _account_security(payload, NotificationVariant.DELETION_CONFIRMED, source_outbox_id)


def export_ready_draft(payload: Mapping[str, Any], source_outbox_id: UUID) -> NotificationDraft:
    """`users.export.ready` -> N14 `ready` with the link expiry, target `request(request_id)`
    (BRQ-10 AC12)."""
    return _data_export(
        payload,
        NotificationVariant.READY,
        source_outbox_id,
        params={LINK_EXPIRES_AT: datetime.fromisoformat(str(payload["link_expires_at"]))},
    )


def export_expired_draft(payload: Mapping[str, Any], source_outbox_id: UUID) -> NotificationDraft:
    """`users.export.expired` -> N14 `expired`, target `request(request_id)`."""
    return _data_export(payload, NotificationVariant.EXPIRED, source_outbox_id, params={})


def _account_security(
    payload: Mapping[str, Any],
    variant: NotificationVariant,
    source_outbox_id: UUID,
    *,
    params: Mapping[str, str] | None = None,
    excluded_session_id: UUID | None = None,
) -> NotificationDraft:
    return NotificationDraft(
        recipient_ids=(UUID(str(payload["user_id"])),),
        type=NotificationType.ACCOUNT_SECURITY,
        variant=variant,
        params=params or {},
        is_private_event=False,
        target=SETTINGS_TARGET,
        source_outbox_id=source_outbox_id,
        excluded_session_id=excluded_session_id,
    )


def _data_export(
    payload: Mapping[str, Any],
    variant: NotificationVariant,
    source_outbox_id: UUID,
    *,
    params: Mapping[str, datetime],
) -> NotificationDraft:
    return NotificationDraft(
        recipient_ids=(UUID(str(payload["user_id"])),),
        type=NotificationType.DATA_EXPORT,
        variant=variant,
        params=params,
        is_private_event=False,
        target=NotificationTarget(
            type=NotificationTargetType.REQUEST, request_id=UUID(str(payload["request_id"]))
        ),
        source_outbox_id=source_outbox_id,
    )
