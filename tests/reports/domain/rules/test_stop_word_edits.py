"""Stop-word term normalization and the edit plan of the admin list (story 10-20; BRQ-04 S5
step 1, A15; Decision D-21)."""

from datetime import UTC, datetime
from uuid import uuid4

import pytest

from app.common.exceptions.base import ApplicationError
from app.modules.reports.domain.entities import StopWordRecord
from app.modules.reports.domain.enums import StopWordLanguage, StopWordSeverity
from app.modules.reports.domain.rules.stop_words import normalized_term, plan_stop_word_edit


def _word(term: str = "Знакомства", severity: StopWordSeverity = StopWordSeverity.CLEAR):
    return StopWordRecord(
        id=uuid4(),
        term=term,
        normalized_term=normalized_term(term),
        language=StopWordLanguage.RU,
        severity=severity,
        added_by_staff_id=uuid4(),
        added_at=datetime(2026, 12, 1, tzinfo=UTC),
        updated_by_staff_id=None,
        updated_at=None,
        archived_at=None,
    )


def _field_error(error: pytest.ExceptionInfo[ApplicationError]) -> str:
    assert error.value.code == "VALIDATION_FAILED"
    return str(error.value.details["field_errors"][0]["field_name"])


def test_a_term_is_stored_normalized() -> None:
    assert normalized_term("  Ёлка   ДЛЯ  Взрослых ") == "елка для взрослых"


@pytest.mark.parametrize("term", ["   ", "\t\n", "\u200b", "_-_"])
def test_a_term_empty_after_normalization_is_refused(term: str) -> None:
    with pytest.raises(ApplicationError) as error:
        normalized_term(term)

    assert _field_error(error) == "term"


def test_a_term_longer_than_the_column_once_normalized_is_refused() -> None:
    # NFKC expands the ligature "ﬃ" into three letters.
    with pytest.raises(ApplicationError) as error:
        normalized_term("ﬃ" * 40)

    assert _field_error(error) == "term"


def test_an_edit_without_term_or_severity_is_refused() -> None:
    with pytest.raises(ApplicationError) as error:
        plan_stop_word_edit(_word(), term=None, severity=None)

    assert _field_error(error) == "term"


def test_the_same_values_change_nothing() -> None:
    word = _word()

    assert plan_stop_word_edit(word, term="Знакомства", severity=StopWordSeverity.CLEAR) is None
    assert plan_stop_word_edit(word, term=None, severity=StopWordSeverity.CLEAR) is None


def test_a_severity_change_keeps_the_term() -> None:
    edit = plan_stop_word_edit(_word(), term=None, severity=StopWordSeverity.AMBIGUOUS)

    assert edit is not None
    assert (edit.term, edit.normalized_term, edit.severity, edit.term_changed) == (
        "Знакомства",
        "знакомства",
        StopWordSeverity.AMBIGUOUS,
        False,
    )


def test_a_new_spelling_of_the_same_term_is_not_a_term_change() -> None:
    edit = plan_stop_word_edit(_word(), term="ЗНАКОМСТВА", severity=None)

    assert edit is not None
    assert (edit.term, edit.term_changed) == ("ЗНАКОМСТВА", False)


def test_a_new_term_is_normalized_and_marked_changed() -> None:
    edit = plan_stop_word_edit(_word(), term=" Свидания  вслепую ", severity=None)

    assert edit is not None
    assert (edit.term, edit.normalized_term, edit.term_changed) == (
        "Свидания  вслепую",
        "свидания вслепую",
        True,
    )
