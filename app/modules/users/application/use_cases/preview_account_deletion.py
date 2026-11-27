from uuid import UUID

from app.common.contracts.event_facts import EventReader
from app.common.contracts.event_membership import EventMembershipReader
from app.modules.users.domain.entities import DeletionPreview
from app.modules.users.domain.rules.deletion_preview import deletion_preview


class PreviewAccountDeletionUseCase:
    """`users_preview_account_deletion` (users.yaml; BRQ-02 S5.1, R7, AC8).

    Reads the user's upcoming organized events from `EventReader` and the participation counts
    from `EventMembershipReader`, and writes nothing. A port failure propagates (503
    `DEPENDENCY_UNAVAILABLE`): default figures are never returned. Allowed in a restricted
    session.
    """

    def __init__(self, events: EventReader, memberships: EventMembershipReader) -> None:
        self._events = events
        self._memberships = memberships

    async def execute(self, user_id: UUID) -> DeletionPreview:
        event_ids = await self._events.list_upcoming_event_ids_by_organizer(user_id)
        event_counts = await self._memberships.get_counts(event_ids) if event_ids else {}
        own_participations = await self._memberships.count_user_active(user_id)
        return deletion_preview(event_ids, event_counts, own_participations)
