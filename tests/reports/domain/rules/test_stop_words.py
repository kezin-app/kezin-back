from uuid import uuid4

import pytest

from app.common.contracts.text_screening import ScreenedText, ScreeningVerdict
from app.modules.reports.domain.entities import StopWordTerm
from app.modules.reports.domain.rules.stop_words import compile_terms, normalize_text, screen_texts


def _term(text: str, severity: str = "clear", language: str = "ru") -> StopWordTerm:
    return StopWordTerm(uuid4(), text, normalize_text(text), language, severity)


def _screen(terms: list[StopWordTerm], *texts: str):
    return screen_texts(
        compile_terms(terms), [ScreenedText(field=f"f{i}", text=t) for i, t in enumerate(texts)]
    )


def test_normalization_lowers_folds_yo_and_collapses_spaces() -> None:
    assert normalize_text("  ЁЖИК   Ёлка\tTEST ") == "ежик елка test"
    assert normalize_text("ＡＢＣ") == "abc"


def test_a_clear_term_matches_as_a_whole_word_in_any_case() -> None:
    result = _screen([_term("знакомства")], "Ищу ЗНАКОМСТВА тут")

    assert result.verdict is ScreeningVerdict.CLEAR and result.rule_code == "P19"
    (match,) = result.matches
    assert (match.field, match.term, match.severity, match.language) == (
        "f0",
        "знакомства",
        "clear",
        "ru",
    )


@pytest.mark.parametrize("text", ["classy event", "assistant", "знакомствам"])
def test_a_term_inside_another_word_does_not_match(text: str) -> None:
    assert _screen([_term("ass"), _term("знакомства")], text).verdict is ScreeningVerdict.PASS


def test_a_phrase_matches_across_extra_spaces_and_yo() -> None:
    result = _screen([_term("ночь вместе")], "Ночь   вместе?")
    assert result.verdict is ScreeningVerdict.CLEAR


def test_clear_beats_ambiguous_and_ambiguous_beats_pass() -> None:
    terms = [_term("date", "ambiguous", "en"), _term("hookup", "clear", "en")]

    assert _screen(terms, "a date").verdict is ScreeningVerdict.AMBIGUOUS
    both = _screen(terms, "a date", "hookup night")
    assert both.verdict is ScreeningVerdict.CLEAR and len(both.matches) == 2
    assert _screen(terms, "chess club").verdict is ScreeningVerdict.PASS


def test_a_term_matches_in_a_text_of_another_language_and_punctuation_bounds_a_word() -> None:
    assert (
        _screen([_term("hookup", language="en")], "ищу, hookup!").verdict is ScreeningVerdict.CLEAR
    )


def test_empty_texts_and_empty_lists_pass() -> None:
    assert _screen([], "anything").verdict is ScreeningVerdict.PASS
    assert _screen([_term("x")], "", "   ").verdict is ScreeningVerdict.PASS
