import logging
from collections.abc import Collection, Mapping, Sequence
from uuid import UUID

from app.common.clock import Clock
from app.common.contracts.accounts import AccountReader
from app.common.contracts.identity import IdentityReader
from app.common.events.jobs import JobRequest
from app.common.events.outbox import EventOutbox
from app.common.exceptions.base import DependencyUnavailableError
from app.common.integrations.sms import SmsMessage, SmsProvider
from app.modules.notifications.domain.interfaces.repositories import NotificationRepository
from app.modules.notifications.domain.rules.delivery import (
    DISPATCH_JOB_NAME,
    dispatch_queueing_lock,
)
from app.modules.notifications.domain.rules.incident_notices import notice_text

logger = logging.getLogger(__name__)


class DeliverIncidentNoticeBatchUseCase:
    """`notifications.deliver_incident_notice_batch` (story 20-12; BRQ-13 S5 step 3, AC11; SPEC
    N-2): for up to 500 recipients of one incident notice, requests `notifications.dispatch` for
    each stored item when the notice goes by push, and sends the SMS when it goes by SMS: the
    text in the recipient's language (else `ru`), the phone read at send time through
    `IdentityReader.get_phone` and never stored or logged.

    A recipient without a phone gets no SMS. An SMS the provider does not take
    (`DependencyUnavailableError`) is logged and not retried, so a provider outage never makes the
    run repeat the messages already sent; any other failure fails the run, which the worker
    retries (at-least-once, D-NTF-12-7). Runs in the job's
    transaction; the worker commits."""

    def __init__(
        self,
        notifications: NotificationRepository,
        accounts: AccountReader,
        identities: IdentityReader,
        sms: SmsProvider,
        outbox: EventOutbox,
        clock: Clock,
    ) -> None:
        self._notifications = notifications
        self._accounts = accounts
        self._identities = identities
        self._sms = sms
        self._outbox = outbox
        self._clock = clock

    async def execute(
        self,
        notice_id: UUID,
        user_ids: Sequence[UUID],
        channels: Collection[str],
        texts: Mapping[str, str],
    ) -> None:
        pushed = await self._request_pushes(notice_id, user_ids) if "push" in channels else 0
        sent = skipped = failed = 0
        if "sms" in channels and texts:
            sent, skipped, failed = await self._send_sms(notice_id, user_ids, texts)
        logger.info(
            "incident_notice_batch_delivered notice_id=%s recipients=%s pushes=%s sms_sent=%s "
            "sms_no_phone=%s sms_failed=%s",
            notice_id,
            len(user_ids),
            pushed,
            sent,
            skipped,
            failed,
        )

    async def _request_pushes(self, notice_id: UUID, user_ids: Sequence[UUID]) -> int:
        now = self._clock()
        notification_ids = await self._notifications.list_ids_by_source(notice_id, user_ids)
        for notification_id in notification_ids:
            await self._outbox.request_job(
                JobRequest(
                    job_name=DISPATCH_JOB_NAME,
                    args={"notification_id": str(notification_id)},
                    queueing_lock=dispatch_queueing_lock(notification_id, now),
                )
            )
        return len(notification_ids)

    async def _send_sms(
        self, notice_id: UUID, user_ids: Sequence[UUID], texts: Mapping[str, str]
    ) -> tuple[int, int, int]:
        languages = await self._accounts.get_languages(user_ids)
        sent = skipped = failed = 0
        for user_id in user_ids:
            phone = await self._identities.get_phone(user_id)
            text = notice_text(texts, languages.get(user_id))
            if not phone or not text:
                skipped += 1
                continue
            try:
                await self._sms.send(SmsMessage(phone_number=phone, text=text))
            except DependencyUnavailableError:
                logger.warning(
                    "incident_notice_sms_failed notice_id=%s user_id=%s", notice_id, user_id
                )
                failed += 1
            else:
                sent += 1
        return sent, skipped, failed
