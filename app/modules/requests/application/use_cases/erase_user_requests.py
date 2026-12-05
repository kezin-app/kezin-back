from uuid import UUID

from app.modules.requests.domain.interfaces.repositories import RequestProjectionRepository


class EraseUserRequestsUseCase:
    """Deletes every request row of an account and its timeline (BRQ-02 R13, R7; Decision
    Q-AUTH-1; requests-design.md §Lifecycle). Used for `users.user.deleted` (the deleted account)
    and `users.user.merged` (the provisional account; the merged account's list fills again from
    the next source event). A second delivery deletes nothing."""

    def __init__(self, projection: RequestProjectionRepository) -> None:
        self._projection = projection

    async def execute(self, user_id: UUID) -> int:
        return await self._projection.delete_for_user(user_id)
