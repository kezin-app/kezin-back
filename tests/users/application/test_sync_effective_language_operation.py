import asyncio
from datetime import UTC, datetime

from app.modules.users.application.operations.sync_effective_language_operation import (
    sync_effective_language,
)
from app.modules.users.domain.entities import AccountSettings, SettingsChange
from app.modules.users.domain.enums import InterfaceLanguage, UserLanguage
from tests.users.fakes import AccountRepositoryFake, make_app_account

NOW = datetime(2026, 11, 27, 6, 0, tzinfo=UTC)


def _sync(accounts: AccountRepositoryFake, request_language: str) -> AccountSettings:
    assert accounts.account is not None
    return asyncio.run(
        sync_effective_language(
            accounts,
            user_id=accounts.account.user_id,
            settings=accounts.account.settings,
            request_language=request_language,
            now=NOW,
        )
    )


def test_system_writes_the_request_language_when_it_differs() -> None:
    accounts = AccountRepositoryFake(make_app_account(effective_language=UserLanguage.RU))

    settings = _sync(accounts, "kk")

    assert settings.effective_language is UserLanguage.KK
    assert accounts.setting_writes == [SettingsChange(effective_language=UserLanguage.KK)]


def test_an_unchanged_language_writes_nothing_and_returns_the_same_settings() -> None:
    account = make_app_account(effective_language=UserLanguage.KK)
    accounts = AccountRepositoryFake(account)

    settings = _sync(accounts, "kk")

    assert settings is account.settings
    assert accounts.setting_writes == []


def test_an_unsupported_request_language_is_russian() -> None:
    accounts = AccountRepositoryFake(make_app_account(effective_language=UserLanguage.EN))

    assert _sync(accounts, "de").effective_language is UserLanguage.RU


def test_a_manual_choice_keeps_its_language() -> None:
    account = make_app_account(
        interface_language=InterfaceLanguage.EN, effective_language=UserLanguage.EN
    )
    accounts = AccountRepositoryFake(account)

    assert _sync(accounts, "kk") is account.settings
    assert accounts.setting_writes == []
