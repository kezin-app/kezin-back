"""The consents response from the latest record of each type (users.yaml `UserConsentsResponse`;
users-design.md §C5 reset notice)."""

from collections.abc import Mapping

from app.modules.users.application.dto import ConsentsDto, ConsentStateDto, PendingConsentDto
from app.modules.users.domain.entities import ConsentRecord
from app.modules.users.domain.enums import ConsentType
from app.modules.users.domain.rules.consent_changes import (
    MARKETING_MAX_SENDS_PER_7_DAYS,
    is_reset_notice_due,
)

_NEVER_RECORDED = ConsentStateDto(
    granted=False, documents=(), changed_at=None, method=None, reset_due_to_text_change=False
)


def to_consents_dto(
    latest: Mapping[ConsentType, ConsentRecord],
    pending_consents: tuple[PendingConsentDto, ...],
) -> ConsentsDto:
    """`reset_due_to_text_change` is computed for C5 only; it is always false for C1 and C2."""
    return ConsentsDto(
        c1=to_consent_state_dto(latest.get(ConsentType.C1), with_reset_notice=False),
        c2=to_consent_state_dto(latest.get(ConsentType.C2), with_reset_notice=False),
        c5=to_consent_state_dto(latest.get(ConsentType.C5), with_reset_notice=True),
        marketing_max_sends_per_7_days=MARKETING_MAX_SENDS_PER_7_DAYS,
        pending_consents=pending_consents,
    )


def to_consent_state_dto(
    record: ConsentRecord | None, *, with_reset_notice: bool
) -> ConsentStateDto:
    """A never-recorded type reads as not granted, without documents, time or method."""
    if record is None:
        return _NEVER_RECORDED
    return ConsentStateDto(
        granted=record.granted,
        documents=record.documents,
        changed_at=record.recorded_at,
        method=record.method,
        reset_due_to_text_change=with_reset_notice and is_reset_notice_due(record),
    )
