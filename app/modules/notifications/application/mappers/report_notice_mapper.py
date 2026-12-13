"""Builds the creation-pipeline draft of N10 and N11 from a reports event payload (story 20-10;
`notifications.md` §2, §6.2, `_events.md`). Payload values arrive as JSON text. A `None` result
means the event creates no notification. N11 params are the rule and the dates only: no reporter,
no invitation and no case text can reach them (BRQ-10 R7)."""

from collections.abc import Mapping
from datetime import datetime
from typing import Any
from uuid import UUID

from app.modules.notifications.application.dto import GuestCaseEmail, NotificationDraft
from app.modules.notifications.domain.entities import NotificationTarget
from app.modules.notifications.domain.enums import (
    NotificationTargetType,
    NotificationType,
    NotificationVariant,
)
from app.modules.notifications.domain.rules.params import (
    APPEAL_UNTIL,
    CASE_NUMBER,
    ENDS_AT,
    RULE_CODE,
)
from app.modules.notifications.domain.rules.report_notices import (
    case_created_recipients,
    case_status_recipients,
    n10_status_variant,
    notifies_moderation_subject,
    reverted_action_variant,
    sends_guest_email,
)


def case_received_draft(
    payload: Mapping[str, Any], source_outbox_id: UUID
) -> NotificationDraft | None:
    """`reports.case.created` -> N10 `received` to the reporter only, target `request(case_id)`."""
    recipients = case_created_recipients(
        _optional_id(payload.get("reporter_user_id")),
        str(payload["target_type"]),
        _optional_id(payload.get("target_owner_user_id")),
    )
    return _case_update(payload, recipients, NotificationVariant.RECEIVED, source_outbox_id)


def case_status_draft(
    payload: Mapping[str, Any], source_outbox_id: UUID
) -> NotificationDraft | None:
    """`reports.case.status_changed` -> N10 `answered` / `status_changed` to the reporter and
    to `notify_subject_user_id`, target `request(case_id)`."""
    recipients = case_status_recipients(
        _optional_id(payload.get("reporter_user_id")),
        _optional_id(payload.get("notify_subject_user_id")),
    )
    return _case_update(
        payload, recipients, n10_status_variant(str(payload["status"])), source_outbox_id
    )


def guest_case_email(payload: Mapping[str, Any]) -> GuestCaseEmail | None:
    """`reports.case.status_changed` of a guest complaint -> the e-mail to `reporter_email`."""
    address = _optional_text(payload.get("reporter_email"))
    if address is None or not sends_guest_email(str(payload["kind"]), address):
        return None
    return GuestCaseEmail(
        address=address.strip(),
        case_number=str(payload["case_number"]),
        variant=n10_status_variant(str(payload["status"])),
    )


def moderation_decision_draft(
    payload: Mapping[str, Any], source_outbox_id: UUID
) -> NotificationDraft | None:
    """`reports.moderation_action.applied` -> N11 `applied` to `subject_user_id` with the rule,
    the end of the measure and the appeal deadline, target `decision(action_id)`."""
    subject = _optional_id(payload.get("subject_user_id"))
    if subject is None or not notifies_moderation_subject(str(payload["action_type"]), subject):
        return None
    return _decision(
        subject,
        NotificationVariant.APPLIED,
        UUID(str(payload["action_id"])),
        source_outbox_id,
        params={
            RULE_CODE: _optional_text(payload.get("rule_code")),
            ENDS_AT: _optional_time(payload.get("ends_at")),
            APPEAL_UNTIL: _optional_time(payload.get("appeal_until")),
        },
    )


def moderation_reverted_draft(
    payload: Mapping[str, Any], source_outbox_id: UUID
) -> NotificationDraft | None:
    """`reports.moderation_action.reverted` -> N11 to `subject_user_id` for a Restore or an
    upheld appeal (BRQ-13 A10): `lifted` for an account measure, `reversed` for a content one,
    target `decision(reverted_action_id)`, which now reads as reverted. No rule, no reporter.
    Nothing for a measure cancelled before it took effect (A5): there is nothing to lift."""
    subject = _optional_id(payload.get("subject_user_id"))
    if subject is None or payload.get("reverted_was_applied") is False:
        return None
    return _decision(
        subject,
        reverted_action_variant(str(payload["reverted_action_type"])),
        UUID(str(payload["reverted_action_id"])),
        source_outbox_id,
        params={},
    )


def automated_decision_applied_draft(
    payload: Mapping[str, Any], source_outbox_id: UUID
) -> NotificationDraft:
    """`reports.automated_decision.applied` -> N11 `applied` with Appeal, target
    `decision(automated_decision_id)`."""
    return _decision(
        UUID(str(payload["user_id"])),
        NotificationVariant.APPLIED,
        UUID(str(payload["automated_decision_id"])),
        source_outbox_id,
        params={
            ENDS_AT: _optional_time(payload.get("ends_at")),
            APPEAL_UNTIL: _optional_time(payload.get("appeal_until")),
        },
    )


def automated_decision_lifted_draft(
    payload: Mapping[str, Any], source_outbox_id: UUID
) -> NotificationDraft:
    """`reports.automated_decision.lifted` -> N11 `lifted`, whatever the lift reason."""
    return _decision(
        UUID(str(payload["user_id"])),
        NotificationVariant.LIFTED,
        UUID(str(payload["automated_decision_id"])),
        source_outbox_id,
        params={},
    )


def _case_update(
    payload: Mapping[str, Any],
    recipients: tuple[UUID, ...],
    variant: NotificationVariant,
    source_outbox_id: UUID,
) -> NotificationDraft | None:
    if not recipients:
        return None
    return NotificationDraft(
        recipient_ids=recipients,
        type=NotificationType.CASE_UPDATE,
        variant=variant,
        params={CASE_NUMBER: str(payload["case_number"])},
        is_private_event=False,
        target=NotificationTarget(
            type=NotificationTargetType.REQUEST, request_id=UUID(str(payload["case_id"]))
        ),
        source_outbox_id=source_outbox_id,
    )


def _decision(
    user_id: UUID,
    variant: NotificationVariant,
    decision_id: UUID,
    source_outbox_id: UUID,
    *,
    params: Mapping[str, str | datetime | None],
) -> NotificationDraft:
    return NotificationDraft(
        recipient_ids=(user_id,),
        type=NotificationType.DECISION_APPLIED,
        variant=variant,
        params=params,
        is_private_event=False,
        target=NotificationTarget(type=NotificationTargetType.DECISION, decision_id=decision_id),
        source_outbox_id=source_outbox_id,
    )


def _optional_id(value: object) -> UUID | None:
    return None if value is None else UUID(str(value))


def _optional_text(value: object) -> str | None:
    return None if value is None else str(value)


def _optional_time(value: object) -> datetime | None:
    return None if value is None else datetime.fromisoformat(str(value))
