import json

import pytest

from tool.seed.validate_reports_seed import SEED_DIR, main, validate_stop_words


def _word(**changes: str) -> dict[str, str]:
    return {"term": "term", "language": "en", "severity": "clear", **changes}


def test_the_committed_seed_is_valid() -> None:
    words = json.loads((SEED_DIR / "stop_words.json").read_text(encoding="utf-8"))

    assert validate_stop_words(words) == []
    assert {(w["language"], w["severity"]) for w in words} == {
        (language, severity)
        for language in ("ru", "kk", "en")
        for severity in ("clear", "ambiguous")
    }
    assert main([]) == 0


@pytest.mark.parametrize(
    ("words", "problem"),
    [
        ([], "non-empty list"),
        ([_word(term="Term")], "normalized form"),
        ([_word(term="ёж")], "normalized form"),
        ([_word(term="two  words")], "normalized form"),
        ([_word(term="!!!")], "letter or digit"),
        ([_word(term="a" * 101)], "at most 100"),
        ([_word(language="de")], "language must be one of"),
        ([_word(severity="block")], "severity must be one of"),
        ([_word(severity="ambiguous")], "needs a reason"),
        ([_word(reason="why")], "keys must be exactly"),
        ([_word(), _word(language="ru")], "duplicate term"),
    ],
)
def test_a_broken_stop_word_file_is_reported(words: list[dict[str, str]], problem: str) -> None:
    assert any(problem in found for found in validate_stop_words(words))
