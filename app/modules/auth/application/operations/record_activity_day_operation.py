"""Recording of the daily active-user row (auth.md §2.4; BRQ-13 S4 step 1)."""

from datetime import datetime
from uuid import UUID

from app.modules.auth.domain.interfaces.repositories import AuthRepository
from app.modules.auth.domain.rules.activity_days import activity_day, is_kz_phone


async def record_activity_day(repository: AuthRepository, *, user_id: UUID, at: datetime) -> None:
    """Record the app user's activity for the Asia/Almaty day of `at`, in the caller's
    transaction. The first record of a day wins; later ones on that day change nothing."""
    phone = await repository.get_phone(user_id)
    await repository.add_activity_day(
        day=activity_day(at), user_id=user_id, is_kz=is_kz_phone(phone)
    )
