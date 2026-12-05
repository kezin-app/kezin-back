from uuid import UUID

from app.modules.plans.domain.interfaces.repositories import PlanReminderRepository


class EraseUserRemindersUseCase:
    """`users.user.deleted` → delete every reminder of the user, any status (`plans.md` §6.2;
    plans-design.md "Reminders": cancel and delete; D-PLN-46).

    Deleting the rows is the cancellation: a queued `plans.send_reminder` run finds no row and is
    a no-op. Nothing of plans is kept under a legal hold (D-PLN-32). Later joins of the user are
    dropped by `filter_erased`.
    """

    def __init__(self, reminders: PlanReminderRepository) -> None:
        self._reminders = reminders

    async def execute(self, user_id: UUID) -> int:
        return await self._reminders.delete_by_user(user_id)
