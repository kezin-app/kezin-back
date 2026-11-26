import asyncio

from app.common.contracts.text_screening import ScreenedText, ScreeningResult, ScreeningVerdict
from app.modules.users.infrastructure.integrations.pass_text_screener import PassTextScreener


def test_every_text_passes_under_rule_p19() -> None:
    result = asyncio.run(
        PassTextScreener().screen([ScreenedText(field="display_name", text="Any name")])
    )

    assert result == ScreeningResult(verdict=ScreeningVerdict.PASS, matches=(), rule_code="P19")
