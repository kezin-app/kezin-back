from collections.abc import Sequence
from uuid import UUID

from app.common.contracts.text_screening import (
    ScreenedText,
    ScreeningResult,
    ScreeningVerdict,
    TextScreeningService,
)
from app.modules.events.domain.exceptions import EventContentProhibitedError


async def screen_event_text(
    *,
    title: str,
    description: str,
    photo_captions: Sequence[tuple[UUID, str]],
    screening: TextScreeningService,
) -> ScreeningResult:
    """Screens the title, the description and the photo captions (BRQ-04 S5.1-S5.3, AC11).

    A clear match refuses with rule P19; an ambiguous one is returned so the event goes to
    review. A failing screening port propagates: the platform answers 503 and nothing is saved.
    """
    texts = [
        ScreenedText(field="title", text=title),
        ScreenedText(field="description", text=description),
        *(
            ScreenedText(field=f"photo_caption:{media_id}", text=caption)
            for media_id, caption in photo_captions
        ),
    ]
    result = await screening.screen(texts)
    if result.verdict is ScreeningVerdict.CLEAR:
        raise EventContentProhibitedError(rule_reference=result.rule_code)
    return result
