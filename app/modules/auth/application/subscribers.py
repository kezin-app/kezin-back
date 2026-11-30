"""Event subscribers auth declares (auth.md §6.2). The composition root builds them with their
repositories and lists them in `build_subscribers()`."""

import logging
from collections.abc import Callable
from typing import Final

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.events.envelope import EventEnvelope
from app.common.events.subscriber import Subscriber
from app.modules.auth.application.mappers.user_deletion_mapper import parse_user_deletion
from app.modules.auth.application.use_cases.remove_deleted_user_access import (
    RemoveDeletedUserAccessUseCase,
)
from app.modules.auth.domain.interfaces.repositories import AuthRepository

logger = logging.getLogger(__name__)

ERASE_DELETED_USER_SUBSCRIBER: Final = "auth.erase_deleted_user"
USER_DELETED_EVENT: Final = "users.user.deleted"
USER_DELETED_EVENT_VERSION: Final = 2


class _EraseDeletedUserSubscriber(Subscriber):
    name = ERASE_DELETED_USER_SUBSCRIBER
    event_name = USER_DELETED_EVENT
    event_version = USER_DELETED_EVENT_VERSION

    def __init__(self, repository_for: Callable[[AsyncSession], AuthRepository]) -> None:
        self._repository_for = repository_for

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        deletion = parse_user_deletion(event.payload, aggregate_id=event.aggregate_id)
        removed = await RemoveDeletedUserAccessUseCase(self._repository_for(session)).execute(
            deletion
        )
        logger.info(
            "auth_deleted_user_erased user_id=%s outbox_id=%s identities=%s sessions=%s staff_credentials=%s kept=%s",
            deletion.user_id,
            event.outbox_id,
            removed.identities,
            removed.sessions,
            removed.staff_credentials,
            len(deletion.kept_object_ids),
        )


def erase_deleted_user_subscriber(
    repository_for: Callable[[AsyncSession], AuthRepository],
) -> Subscriber:
    return _EraseDeletedUserSubscriber(repository_for)
