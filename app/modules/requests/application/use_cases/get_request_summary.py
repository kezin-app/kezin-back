from uuid import UUID

from app.modules.requests.domain.interfaces.repositories import RequestRepository


class GetRequestSummaryUseCase:
    """`requests_get_summary` (BRQ-02 S8.1, AC14): the number of active (`under_review`)
    requests, one COUNT over `ix_requests_user_status_created`."""

    def __init__(self, requests: RequestRepository) -> None:
        self._requests = requests

    async def execute(self, user_id: UUID) -> int:
        return await self._requests.count_active(user_id)
