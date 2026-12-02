"""`TextScreeningService`: events screens titles and descriptions, users screens display names
(reports.md §5.1; BRQ-04 S5, A15, AC11; BRQ-01 R11). Reads only."""

from collections.abc import Callable, Sequence

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.text_screening import ScreenedText, ScreeningResult
from app.modules.reports.application.use_cases.screen_texts import ScreenTextsUseCase
from app.modules.reports.domain.interfaces.repositories import StopWordRepository
from app.modules.reports.domain.interfaces.stores import StopWordCache


class ReportsTextScreeningService:
    def __init__(
        self,
        session: AsyncSession,
        words_for: Callable[[AsyncSession], StopWordRepository],
        cache: StopWordCache,
    ) -> None:
        self._use_case = ScreenTextsUseCase(words_for(session), cache)

    async def screen(self, texts: Sequence[ScreenedText]) -> ScreeningResult:
        return await self._use_case.execute(texts)
