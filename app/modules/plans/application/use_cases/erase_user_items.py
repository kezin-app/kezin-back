from uuid import UUID

from app.modules.plans.domain.interfaces.repositories import PlanItemRepository


class EraseUserItemsUseCase:
    """`users.user.deleted` → delete every My events item of the user, as participant and as
    Organizer (`plans.md` §6.2; `_events.md` users.user.deleted v2).

    `held_scopes` never lists plans objects: plans is not a consumer of
    `users.legal_hold.released`, so nothing of plans is kept under a hold and every item goes
    (D-PLN-32). Later events that would recreate an item are dropped by `filter_erased`.
    Reminders are deleted by their own subscriber (story 18-5).
    """

    def __init__(self, items: PlanItemRepository) -> None:
        self._items = items

    async def execute(self, user_id: UUID) -> int:
        return await self._items.delete_by_user(user_id)
