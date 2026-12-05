import logging
from collections.abc import AsyncIterator, Callable, Collection, Mapping, Sequence
from datetime import datetime
from typing import Literal
from uuid import UUID, uuid4

from app.common.clock import Clock
from app.common.contracts.accounts import AccountReader
from app.common.events.jobs import JobRequest
from app.common.events.outbox import EventOutbox
from app.modules.notifications.domain.entities import NewNotification, NotificationTarget
from app.modules.notifications.domain.enums import (
    DeliveryStatus,
    NotificationTargetType,
    NotificationType,
)
from app.modules.notifications.domain.interfaces.repositories import NotificationRepository
from app.modules.notifications.domain.rules.catalog import counts_in_badge
from app.modules.notifications.domain.rules.delivery import RETENTION
from app.modules.notifications.domain.rules.incident_notices import (
    BATCH_SIZE,
    DELIVER_INCIDENT_NOTICE_BATCH_JOB_NAME,
    IncidentChannel,
    batch_queueing_lock,
    creates_items,
    needs_delivery,
    notice_channels,
)
from app.modules.notifications.domain.rules.params import (
    INCIDENT_TEXTS,
    NotificationParams,
    ParamNotAllowedError,
    build_notification_params,
)

logger = logging.getLogger(__name__)

T = NotificationType


class SendIncidentNoticeUseCase:
    """`IncidentNoticeService.send` (story 20-12; BRQ-13 S5 step 3, AC11; `_ports.md`
    §IncidentNoticeService; Decision Q-NOTIFICATIONS-2; SPEC N-2, N-4).

    Resolves the recipients (the listed users, or every active user page by page), drops unknown
    and erased ids, writes one `incident_notice` item per recipient when the notice goes in-app
    or by push (never switchable, never held), and requests one
    `notifications.deliver_incident_notice_batch` run per 500 recipients for push and SMS.
    Runs on the caller's session and never commits. Raises nothing: an empty audience, no
    known channel or no usable text returns 0 and writes nothing. Texts are never logged."""

    def __init__(
        self,
        notifications: NotificationRepository,
        accounts: AccountReader,
        outbox: EventOutbox,
        clock: Clock,
        new_id: Callable[[], UUID] = uuid4,
    ) -> None:
        self._notifications = notifications
        self._accounts = accounts
        self._outbox = outbox
        self._clock = clock
        self._new_id = new_id

    async def execute(
        self,
        incident_id: UUID,
        audience: Literal["listed_users", "all_active_users"],
        user_ids: Sequence[UUID],
        channels: Collection[str],
        texts: Mapping[str, str],
    ) -> int:
        """The number of recipients."""
        chosen = notice_channels(channels)
        params = self._params(incident_id, texts)
        if audience not in ("listed_users", "all_active_users") or not chosen or params is None:
            logger.error(
                "incident_notice_rejected incident_id=%s audience=%s channels=%s texts_valid=%s",
                incident_id,
                audience,
                ",".join(chosen),
                params is not None,
            )
            return 0
        notice_id = self._new_id()
        now = self._clock()
        recipients = 0
        batch = 0
        async for user_ids_batch in self._batches(audience, user_ids):
            await self._write_batch(
                notice_id, incident_id, batch, user_ids_batch, chosen, params, now
            )
            recipients += len(user_ids_batch)
            batch += 1
        logger.info(
            "incident_notice_sent incident_id=%s notice_id=%s recipients=%s batches=%s channels=%s",
            incident_id,
            notice_id,
            recipients,
            batch,
            ",".join(chosen),
        )
        return recipients

    def _params(self, incident_id: UUID, texts: Mapping[str, str]) -> NotificationParams | None:
        try:
            return build_notification_params(
                T.INCIDENT_NOTICE, {INCIDENT_TEXTS: dict(texts)}, is_private_event=False
            )
        except ParamNotAllowedError:
            logger.exception("incident_notice_texts_invalid incident_id=%s", incident_id)
            return None

    async def _batches(
        self, audience: Literal["listed_users", "all_active_users"], user_ids: Sequence[UUID]
    ) -> AsyncIterator[list[UUID]]:
        if audience == "listed_users":
            listed = list(dict.fromkeys(user_ids))
            for start in range(0, len(listed), BATCH_SIZE):
                kept = await self._known(listed[start : start + BATCH_SIZE])
                if kept:
                    yield kept
            return
        offset = 0
        while True:
            page = list(await self._accounts.list_active_user_ids(offset, BATCH_SIZE))
            if not page:
                return
            offset += len(page)
            kept = await self._known(page)
            if kept:
                yield kept
            if len(page) < BATCH_SIZE:
                return

    async def _known(self, user_ids: list[UUID]) -> list[UUID]:
        profiles = await self._accounts.get_notification_profiles(user_ids)
        existing = [user_id for user_id in user_ids if user_id in profiles]
        if not existing:
            return []
        erased = await self._accounts.filter_erased(existing)
        return [user_id for user_id in existing if user_id not in erased]

    async def _write_batch(
        self,
        notice_id: UUID,
        incident_id: UUID,
        batch: int,
        user_ids: list[UUID],
        channels: tuple[IncidentChannel, ...],
        params: NotificationParams,
        now: datetime,
    ) -> None:
        if creates_items(channels):
            status = DeliveryStatus.PENDING if "push" in channels else DeliveryStatus.NOT_DELIVERED
            await self._notifications.insert_many(
                [self._item(notice_id, user_id, params, status, now) for user_id in user_ids]
            )
        if not needs_delivery(channels):
            return
        args: dict[str, object] = {
            "notice_id": str(notice_id),
            "incident_id": str(incident_id),
            "user_ids": [str(user_id) for user_id in user_ids],
            "channels": list(channels),
        }
        texts = params[INCIDENT_TEXTS]
        if "sms" in channels and isinstance(texts, dict):
            # Staff-written notice text, no personal data (SPEC N-4); the SMS run needs it and has
            # no other source when the notice is not stored in-app (D-NTF-12-6).
            args["texts"] = dict(texts)
        await self._outbox.request_job(
            JobRequest(
                job_name=DELIVER_INCIDENT_NOTICE_BATCH_JOB_NAME,
                args=args,
                queueing_lock=batch_queueing_lock(notice_id, batch),
            )
        )

    def _item(
        self,
        notice_id: UUID,
        user_id: UUID,
        params: NotificationParams,
        status: DeliveryStatus,
        now: datetime,
    ) -> NewNotification:
        return NewNotification(
            id=self._new_id(),
            user_id=user_id,
            type=T.INCIDENT_NOTICE,
            variant=None,
            params=params,
            event_id=None,
            event_title=None,
            target=NotificationTarget(type=NotificationTargetType.NONE),
            source_outbox_id=notice_id,
            merge_key=None,
            merge_window_ends_at=None,
            counts_in_badge=counts_in_badge(T.INCIDENT_NOTICE),
            delivery_status=status,
            held_until=None,
            created_at=now,
            expires_at=now + RETENTION,
        )
