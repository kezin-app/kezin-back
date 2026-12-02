"""Stop-word normalization and whole-word matching (reports.md §2.9; BRQ-04 S5 steps 1-3, R11,
A15; BRQ-01 R11; Decision D-21).

Texts are not language-tagged, so a term matches in a text of any of the three languages. Pure
functions: the compiled list is built once per cache load.
"""

import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass

from app.common.contracts.text_screening import (
    ScreenedText,
    ScreeningResult,
    ScreeningVerdict,
    StopWordMatch,
)
from app.modules.reports.domain.entities import StopWordTerm

RULE_CODE = "P19"
_SPACES = re.compile(r"\s+")


def normalize_text(text: str) -> str:
    """Lower case, NFKC, `ё` -> `е`, spaces collapsed and trimmed (Decision D-21)."""
    folded = unicodedata.normalize("NFKC", text).lower().replace("ё", "е")
    return _SPACES.sub(" ", folded).strip()


@dataclass(frozen=True)
class CompiledStopWord:
    term: StopWordTerm
    pattern: re.Pattern[str]


def compile_terms(terms: Sequence[StopWordTerm]) -> tuple[CompiledStopWord, ...]:
    """One whole-word pattern per term: a letter, digit or underscore on either side is not a
    match, so "ass" does not match "class". A phrase matches as written, with single spaces."""
    compiled: list[CompiledStopWord] = []
    for term in terms:
        normalized = normalize_text(term.normalized_term or term.term)
        if not normalized:
            continue
        pattern = re.compile(rf"(?<!\w){re.escape(normalized)}(?!\w)")
        compiled.append(CompiledStopWord(term, pattern))
    return tuple(compiled)


def screen_texts(
    words: Sequence[CompiledStopWord], texts: Sequence[ScreenedText]
) -> ScreeningResult:
    """`clear` when any clear term matches, else `ambiguous` when any ambiguous term matches,
    else `pass`; every match is returned with the field it came from (rule P19)."""
    matches: list[StopWordMatch] = []
    for screened in texts:
        normalized = normalize_text(screened.text)
        if not normalized:
            continue
        for word in words:
            if word.pattern.search(normalized):
                matches.append(
                    StopWordMatch(
                        field=screened.field,
                        stop_word_id=word.term.id,
                        term=word.term.term,
                        language=word.term.language,  # type: ignore[arg-type]
                        severity=word.term.severity,  # type: ignore[arg-type]
                    )
                )
    if any(match.severity == "clear" for match in matches):
        verdict = ScreeningVerdict.CLEAR
    elif matches:
        verdict = ScreeningVerdict.AMBIGUOUS
    else:
        verdict = ScreeningVerdict.PASS
    return ScreeningResult(verdict=verdict, matches=tuple(matches), rule_code=RULE_CODE)
