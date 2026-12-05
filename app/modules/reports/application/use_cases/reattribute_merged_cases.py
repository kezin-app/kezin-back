import logging
from collections.abc import Mapping
from typing import Any
from uuid import UUID

from app.modules.reports.domain.interfaces.repositories import MergeRepository

logger = logging.getLogger(__name__)


class ReattributeMergedCasesUseCase:
    """`users.user.merged` (reports.md §6.2; Q-AUTH-1): the cases a provisional account filed
    belong to the account it was merged into. Moderation actions are immutable and keep their
    subject; only cases and groups move. A repeated event moves nothing."""

    def __init__(self, merges: MergeRepository) -> None:
        self._merges = merges

    async def execute(self, payload: Mapping[str, Any]) -> int:
        provisional = UUID(str(payload["user_id"]))
        target = UUID(str(payload["merged_into_user_id"]))
        if provisional == target:
            return 0
        moved = await self._merges.reattribute(provisional, target)
        logger.info("reports_cases_reattributed moved=%s", moved)
        return moved
