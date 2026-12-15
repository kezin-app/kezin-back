from pathlib import Path

import pytest

from app.modules.auth.infrastructure.integrations.file_common_password_provider import (
    BREACHED_PASSWORDS_PATH,
    COMMON_PASSWORDS_PATH,
    FileCommonPasswordProvider,
    read_common_passwords,
)


def test_entries_are_case_folded_and_comments_and_blank_lines_are_skipped(tmp_path: Path) -> None:
    path = tmp_path / "list.txt"
    path.write_text("# header\n\nPassWord1234!\n  trimmed-entry-1  \n", encoding="utf-8")

    provider = FileCommonPasswordProvider(read_common_passwords(path))

    assert provider.is_common("password1234!")
    assert provider.is_common("PASSWORD1234!")
    assert provider.is_common("Trimmed-Entry-1")
    assert not provider.is_common("# header")
    assert not provider.is_common("")


def test_an_empty_list_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "list.txt"
    path.write_text("# only a comment\n", encoding="utf-8")

    with pytest.raises(ValueError):
        FileCommonPasswordProvider(read_common_passwords(path))


def test_the_bundled_list_is_found_and_holds_only_entries_of_12_or_more_characters() -> None:
    passwords = read_common_passwords(COMMON_PASSWORDS_PATH)

    assert len(passwords) > 500
    assert all(len(password) >= 12 for password in passwords)
    provider = FileCommonPasswordProvider(passwords)
    assert provider.is_common("PasswordPassword")
    assert provider.is_common("123456789012")
    assert not provider.is_common("synthetic-unlisted-password-1")


def test_the_breached_list_is_bundled_and_holds_only_entries_of_12_or_more_characters() -> None:
    passwords = read_common_passwords(BREACHED_PASSWORDS_PATH)

    assert len(passwords) > 1000
    assert all(len(password) >= 12 for password in passwords)
    provider = FileCommonPasswordProvider(read_common_passwords())
    assert provider.is_common("1QAZ2WSX3EDC")
    assert provider.is_common("q1w2e3r4t5y6")
    assert provider.is_common("PasswordPassword")
    assert not provider.is_common("synthetic-unlisted-password-1")


def test_every_bundled_list_is_read_by_default(tmp_path: Path) -> None:
    first = tmp_path / "first.txt"
    second = tmp_path / "second.txt"
    first.write_text("first-entry-0001\n", encoding="utf-8")
    second.write_text("second-entry-002\n", encoding="utf-8")

    assert read_common_passwords((first, second)) == {"first-entry-0001", "second-entry-002"}
