"""Which account, session and export events become N13 / N14 or a cleanup (story 20-7;
`notifications.md` §6.2; BRQ-10 S2, 4.2, 4.7, AC7, AC12; BRQ-01 S8; BRQ-02 A10)."""

from collections.abc import Iterable
from typing import Final
from uuid import UUID

from app.modules.notifications.domain.enums import DeliveryStatus

APP_SESSION_KIND: Final = "app"
REVOKED_BY_USER: Final = "revoked_by_user"
MARKETING_CONSENT: Final = "c5"

# A marketing item no device has received yet: created, held for quiet hours, or `sending`
# (every device failed so far and a retry is due; one accepted device makes it `delivered`).
# C5 withdrawal stops these at once (BRQ-10 S2 step 4, AC7; D-E20-4).
QUEUED_STATUSES: Final = frozenset(
    {DeliveryStatus.PENDING, DeliveryStatus.HELD, DeliveryStatus.SENDING}
)


def notifies_new_sign_in(session_kind: str) -> bool:
    """N13 "new sign-in" follows app sessions only, never staff sessions (`_events.md`)."""
    return session_kind == APP_SESSION_KIND


def has_other_device(device_session_ids: Iterable[UUID], new_session_id: UUID) -> bool:
    """The user already has a device on another session: only then is a sign-in "new"
    (D-NTF-7-2). A first sign-in or a registration has none."""
    return any(session_id != new_session_id for session_id in device_session_ids)


def notifies_signed_out_elsewhere(reason: str) -> bool:
    """N13 "signed out elsewhere" only when the user ended the session from another device."""
    return reason == REVOKED_BY_USER


def withdraws_marketing(consent_type: str, granted: bool) -> bool:
    return consent_type == MARKETING_CONSENT and not granted
