from collections.abc import Callable
from dataclasses import dataclass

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
