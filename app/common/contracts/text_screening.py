"""Text screening port. Owner: reports. Consumers: events, users.

Until the reports epic, users binds it to an interim adapter that passes every text.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Literal, Protocol
from uuid import UUID


class ScreeningVerdict(StrEnum):
    PASS = "pass"
    AMBIGUOUS = "ambiguous"
    CLEAR = "clear"


@dataclass(frozen=True)
class ScreenedText:
    field: str  # e.g. "title", "description", "photo_caption:<media_id>", "display_name"
    text: str


@dataclass(frozen=True)
class StopWordMatch:
    field: str
    stop_word_id: UUID
    term: str
    language: Literal["ru", "kk", "en"]
    severity: Literal["clear", "ambiguous"]


@dataclass(frozen=True)
class ScreeningResult:
    verdict: ScreeningVerdict
    matches: tuple[StopWordMatch, ...]
    rule_code: str  # "P19"; copied into ErrorDetails.rule_reference


class TextScreeningService(Protocol):
    async def screen(self, texts: Sequence[ScreenedText]) -> ScreeningResult: ...
