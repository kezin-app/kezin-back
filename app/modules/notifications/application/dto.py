from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import TypedDict
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.clock import Clock
from app.common.contracts.accounts import AccountReader
from app.common.contracts.attendance_records import AttendanceRecordReader
from app.common.contracts.blocks import BlockReader
from app.common.contracts.consents import ConsentStatusReader
from app.common.contracts.event_facts import EventReader
from app.common.contracts.event_membership import EventMembershipReader
from app.common.contracts.identity import IdentityReader
from app.common.contracts.staff_credentials import StaffCredentialReader
from app.common.events.outbox import EventOutbox
from app.common.integrations.email import EmailProvider
from app.common.integrations.push import PushProvider
from app.common.integrations.sms import SmsProvider
from app.common.pagination.schemas import PaginationMeta
from app.modules.notifications.domain.entities import (
    CenterItem,
    NotificationTarget,
    NotificationText,
    SettingRow,
    StaffAlertInboxItem,
)
from app.modules.notifications.domain.enums import NotificationType, NotificationVariant
from app.modules.notifications.domain.interfaces.integrations import PushTokenCipher
from app.modules.notifications.domain.interfaces.repositories import (
    CheckOffScheduleRepository,
    DeliveryRepository,
    NotificationRepository,
    PushTokenRepository,
    SettingRepository,
    StaffAlertRepository,
    StaffPushTokenRepository,
)
from app.modules.notifications.domain.rules.params import RawParamValue


@dataclass(frozen=True)
class NotificationDeps:
    """Everything the module's subscribers and jobs need from other modules, built once in
    `app/core/dependencies.py`. Readers are per session, so each is a factory over the session of
    the delivery or the job run; the vendor providers are session-free."""

    accounts_for: Callable[[AsyncSession], AccountReader]
    consents_for: Callable[[AsyncSession], ConsentStatusReader]
    events_for: Callable[[AsyncSession], EventReader]
    memberships_for: Callable[[AsyncSession], EventMembershipReader]
    attendance_for: Callable[[AsyncSession], AttendanceRecordReader]
    blocks_for: Callable[[AsyncSession], BlockReader]
    identities_for: Callable[[AsyncSession], IdentityReader]
    staff_credentials_for: Callable[[AsyncSession], StaffCredentialReader]
    outbox_for: Callable[[AsyncSession], EventOutbox]
    push: PushProvider
    sms: SmsProvider
    email: EmailProvider
    clock: Clock
    # Story 20-4: decrypts the stored FCM tokens for delivery (Decision Q-NOTIFICATIONS-6).
    push_token_cipher: PushTokenCipher
    # Story 20-5: the module's own repositories for creation and delivery.
    notifications_for: Callable[[AsyncSession], NotificationRepository]
    deliveries_for: Callable[[AsyncSession], DeliveryRepository]
    push_tokens_for: Callable[[AsyncSession], PushTokenRepository]
    settings_for: Callable[[AsyncSession], SettingRepository]
    # Story 20-12: staff alerts (e-mail job, alert subscribers).
    staff_alerts_for: Callable[[AsyncSession], StaffAlertRepository]
    # Story 20-14: staff web-push tokens.
    staff_push_tokens_for: Callable[[AsyncSession], StaffPushTokenRepository]
    # Story 20-8: the N15 schedules armed and cancelled by the event reactions.
    check_off_schedules_for: Callable[[AsyncSession], CheckOffScheduleRepository]


@dataclass(frozen=True, slots=True)
class SettingsDto:
    """`NotificationSettingsResponse`: the 15 rows and the user's last change (None while every
    type is at its default)."""

    items: list[SettingRow]
    updated_at: datetime | None


@dataclass(frozen=True, slots=True)
class NotificationDraft:
    """What a reaction asks the creation pipeline for (story 20-5): one notification for each
    recipient that survives the filters.

    `params` are raw values for the whitelist builder; `is_private_event` drops location texts.
    `author_id` is the chat author (N9) or invitation sender (N12) whose blockers get nothing
    (BRQ-10 A4). N4 drafts with an `event_id` merge within 10 minutes (A3).
    `excluded_session_id` is the device session the push skips: N13 is about that session
    (story 20-7)."""

    recipient_ids: Sequence[UUID]
    type: NotificationType
    variant: NotificationVariant | None
    params: Mapping[str, RawParamValue | None]
    is_private_event: bool
    target: NotificationTarget
    source_outbox_id: UUID
    event_id: UUID | None = None
    event_title: str | None = None
    author_id: UUID | None = None
    excluded_session_id: UUID | None = None


class DeviceSendResult(StrEnum):
    """The answer to one push to one device (story 20-5). A failure value is also the
    `last_error_code` of the delivery."""

    SENT = "sent"
    PROVIDER_UNAVAILABLE = "provider_unavailable"
    NOT_ACCEPTED = "not_accepted"
    TOKEN_KEY_UNKNOWN = "token_key_unknown"
    INVALID_TOKEN = "invalid_token"

    @property
    def is_failure(self) -> bool:
        return self not in (DeviceSendResult.SENT, DeviceSendResult.INVALID_TOKEN)


@dataclass(frozen=True, slots=True)
class CenterItemDto:
    """`NotificationItem` (story 20-3): the stored item with its texts rendered for the request
    language."""

    item: CenterItem
    text: NotificationText


@dataclass(frozen=True, slots=True)
class CenterPageDto:
    """`NotificationItemPageResponse`."""

    items: tuple[CenterItemDto, ...]
    pagination: PaginationMeta


@dataclass(frozen=True, slots=True)
class ErasedUserData:
    """What an erasure or a merge removed for one user (story 20-7)."""

    push_tokens: int
    settings: int
    notifications: int
    check_off_schedules: int


@dataclass(frozen=True, slots=True)
class StaffAlertDto:
    """`AdminStaffAlert` (story 20-13): the alert with its texts rendered for the request
    language."""

    item: StaffAlertInboxItem
    text: NotificationText


@dataclass(frozen=True, slots=True)
class StaffAlertPageDto:
    """`AdminStaffAlertPageResponse`: `unread_count` is the sidebar badge, independent of the
    page filters."""

    items: tuple[StaffAlertDto, ...]
    unread_count: int
    pagination: PaginationMeta


@dataclass(frozen=True, slots=True)
class GuestCaseEmail:
    """The e-mail a guest complaint's status change sends (story 20-10; BRQ-11 A1): the case
    number and the N10 variant only. The address is read from the event, used once and never
    logged or stored."""

    address: str
    case_number: str
    variant: NotificationVariant

    def __repr__(self) -> str:
        return f"GuestCaseEmail(case_number={self.case_number}, variant={self.variant})"


class CreationKwargs(TypedDict):
    """The keyword arguments of `create_notification` that come from the session's ports."""

    notifications: NotificationRepository
    settings: SettingRepository
    accounts: AccountReader
    blocks: BlockReader
    outbox: EventOutbox
    clock: Clock


@dataclass(frozen=True, slots=True)
class CreationPorts:
    """What the creation pipeline needs on one session (story 20-8): the use cases of the event
    and join reactions pass it on as `create_notification(draft, **ports.kwargs())`."""

    notifications: NotificationRepository
    settings: SettingRepository
    accounts: AccountReader
    blocks: BlockReader
    outbox: EventOutbox
    clock: Clock

    def kwargs(self) -> CreationKwargs:
        return CreationKwargs(
            notifications=self.notifications,
            settings=self.settings,
            accounts=self.accounts,
            blocks=self.blocks,
            outbox=self.outbox,
            clock=self.clock,
        )


def creation_ports(deps: NotificationDeps, session: AsyncSession) -> CreationPorts:
    return CreationPorts(
        notifications=deps.notifications_for(session),
        settings=deps.settings_for(session),
        accounts=deps.accounts_for(session),
        blocks=deps.blocks_for(session),
        outbox=deps.outbox_for(session),
        clock=deps.clock,
    )
