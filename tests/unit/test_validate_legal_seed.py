from pathlib import Path

import pytest

from tool.seed.validate_legal_seed import DOCUMENT_TYPES, LANGUAGES, SEED_DIR, parse_text, validate


def _write_all(directory: Path, *, placeholder: bool) -> None:
    marker = "<!-- PLACEHOLDER -->\n" if placeholder else ""
    for kind in DOCUMENT_TYPES:
        for language in LANGUAGES:
            (directory / f"{kind}.{language}.md").write_text(
                f"{marker}---\ntitle: T\nsummary: S\n---\n\nBody\n", encoding="utf-8"
            )


def test_the_committed_seed_is_complete_and_marked_as_placeholder() -> None:
    problems, files, placeholders = validate(SEED_DIR, production=False)

    assert problems == []
    assert files == 24
    assert placeholders == 24


def test_production_mode_rejects_every_placeholder() -> None:
    problems, _, _ = validate(SEED_DIR, production=True)

    assert len(problems) == 24
    assert all("placeholder" in problem for problem in problems)


def test_a_complete_real_seed_passes_production(tmp_path: Path) -> None:
    _write_all(tmp_path, placeholder=False)

    assert validate(tmp_path, production=True) == ([], 24, 0)


def test_missing_and_unknown_files_are_reported(tmp_path: Path) -> None:
    _write_all(tmp_path, placeholder=False)
    (tmp_path / "terms_of_service.kk.md").unlink()
    (tmp_path / "unknown.ru.md").write_text("x", encoding="utf-8")

    problems, files, _ = validate(tmp_path, production=False)

    assert "terms_of_service.kk.md: missing" in problems
    assert any(problem.startswith("unknown.ru.md") for problem in problems)
    assert files == 23


def test_an_empty_field_and_a_long_title_are_reported(tmp_path: Path) -> None:
    _write_all(tmp_path, placeholder=False)
    (tmp_path / "privacy_policy.ru.md").write_text(
        "---\ntitle:\nsummary: S\n---\n\n", encoding="utf-8"
    )
    (tmp_path / "privacy_policy.en.md").write_text(
        f"---\ntitle: {'x' * 201}\nsummary: S\n---\n\nBody\n", encoding="utf-8"
    )

    problems, _, _ = validate(tmp_path, production=False)

    assert "privacy_policy.ru.md: empty title" in problems
    assert "privacy_policy.ru.md: empty body" in problems
    assert "privacy_policy.en.md: title longer than 200 characters" in problems


@pytest.mark.parametrize(
    "content",
    ["no front matter", "---\ntitle: T\n", "---\nbad line\n---\nbody", "---\nauthor: x\n---\nbody"],
)
def test_malformed_front_matter_is_refused(content: str) -> None:
    with pytest.raises(ValueError):
        parse_text(content)
