import asyncio

import pytest

from app.modules.users.application.dto import UpdateSettingsCommand
from app.modules.users.application.use_cases.update_settings import UpdateSettingsUseCase
from app.modules.users.domain.entities import AccountSettings, SettingsChange
from app.modules.users.domain.enums import FeedMode, InterfaceLanguage, UserLanguage
from tests.users.fakes import AccountRepositoryFake, UnitOfWorkSpy, make_app_account

SYSTEM = InterfaceLanguage.SYSTEM


def _update(
    accounts: AccountRepositoryFake,
    unit_of_work: UnitOfWorkSpy,
    *,
    interface_language: InterfaceLanguage | None = None,
    feed_mode: FeedMode | None = None,
    request_language: str = "ru",
) -> AccountSettings:
    assert accounts.account is not None
    return asyncio.run(
        UpdateSettingsUseCase(accounts, unit_of_work).execute(
            accounts.account.user_id,
            UpdateSettingsCommand(
                interface_language=interface_language,
                feed_mode=feed_mode,
                request_language=request_language,
            ),
        )
    )


def test_a_manual_language_becomes_the_effective_language() -> None:
    accounts = AccountRepositoryFake(make_app_account(effective_language=UserLanguage.RU))
    unit_of_work = UnitOfWorkSpy()

    settings = _update(
        accounts, unit_of_work, interface_language=InterfaceLanguage.EN, request_language="kk"
    )

    assert (settings.interface_language, settings.effective_language) == (
        InterfaceLanguage.EN,
        UserLanguage.EN,
    )
    assert accounts.setting_writes == [
        SettingsChange(interface_language=InterfaceLanguage.EN),
        SettingsChange(effective_language=UserLanguage.EN),
    ]
    assert unit_of_work.commits == 1


def test_back_to_system_takes_the_request_language() -> None:
    accounts = AccountRepositoryFake(
        make_app_account(
            interface_language=InterfaceLanguage.EN, effective_language=UserLanguage.EN
        )
    )

    settings = _update(accounts, UnitOfWorkSpy(), interface_language=SYSTEM, request_language="kk")

    assert (settings.interface_language, settings.effective_language) == (SYSTEM, UserLanguage.KK)


def test_feed_mode_alone_keeps_the_languages() -> None:
    accounts = AccountRepositoryFake(make_app_account(effective_language=UserLanguage.KK))

    settings = _update(
        accounts, UnitOfWorkSpy(), feed_mode=FeedMode.NON_PERSONALIZED, request_language="kk"
    )

    assert settings.feed_mode is FeedMode.NON_PERSONALIZED
    assert accounts.setting_writes == [SettingsChange(feed_mode=FeedMode.NON_PERSONALIZED)]


def test_values_equal_to_the_stored_ones_write_and_commit_nothing() -> None:
    account = make_app_account(effective_language=UserLanguage.RU)
    accounts = AccountRepositoryFake(account)
    unit_of_work = UnitOfWorkSpy()

    settings = _update(
        accounts, unit_of_work, interface_language=SYSTEM, feed_mode=FeedMode.PERSONALIZED
    )

    assert settings == account.settings
    assert (accounts.setting_writes, unit_of_work.commits) == ([], 0)


def test_a_failed_write_rolls_back() -> None:
    class FailingAccounts(AccountRepositoryFake):
        async def update_settings(self, *args: object) -> None:
            raise RuntimeError("database down")

    accounts = FailingAccounts(make_app_account())
    unit_of_work = UnitOfWorkSpy()

    with pytest.raises(RuntimeError):
        _update(accounts, unit_of_work, feed_mode=FeedMode.NON_PERSONALIZED)
    assert (unit_of_work.commits, unit_of_work.rollbacks) == (0, 1)
