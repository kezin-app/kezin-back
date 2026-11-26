"""INTERIM (epic 3): stands in for reports `TextScreeningService` until the reports epic.

Every text passes, so `DISPLAY_NAME_NOT_ALLOWED` cannot be reached yet (D-E3-3).
"""

from collections.abc import Sequence

from app.common.contracts.text_screening import ScreenedText, ScreeningResult, ScreeningVerdict

_RULE_CODE = "P19"


class PassTextScreener:
    """INTERIM (epic 3): stands in for reports `TextScreeningService` until the reports epic."""

    async def screen(self, texts: Sequence[ScreenedText]) -> ScreeningResult:
        return ScreeningResult(verdict=ScreeningVerdict.PASS, matches=(), rule_code=_RULE_CODE)
