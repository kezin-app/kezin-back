import asyncio
from uuid import uuid4

import pytest

from app.modules.users.application.use_cases.get_settings import GetSettingsUseCase
from app.modules.users.domain.enums import FeedMode, InterfaceLanguage, UserLanguage
from app.modules.users.domain.exceptions import AppAccountMissingError
from tests.users.fakes import AccountRepositoryFake, UnitOfWorkSpy, make_app_account


def test_returns_the_settings_without_a_commit_when_nothing_changes() -> None:
    account = make_app_account(
        effective_language=UserLanguage.KK, feed_mode=FeedMode.NON_PERSONALIZED
    )
    accounts = AccountRepositoryFake(account)
    unit_of_work = UnitOfWorkSpy()

    settings = asyncio.run(
        GetSettingsUseCase(accounts, unit_of_work).execute(account.user_id, "kk")
    )

    assert settings == account.settings
    assert (unit_of_work.commits, accounts.setting_writes) == (0, [])


def test_syncs_the_effective_language_and_commits() -> None:
    account = make_app_account(effective_language=UserLanguage.RU)
    accounts = AccountRepositoryFake(account)
    unit_of_work = UnitOfWorkSpy()

    settings = asyncio.run(
        GetSettingsUseCase(accounts, unit_of_work).execute(account.user_id, "en")
    )

    assert settings.interface_language is InterfaceLanguage.SYSTEM
    assert settings.effective_language is UserLanguage.EN
    assert unit_of_work.commits == 1


@pytest.mark.parametrize("display_name", [None, "missing row"])
def test_an_account_without_an_app_profile_is_a_defect(display_name: str | None) -> None:
    account = make_app_account(display_name=display_name)
    accounts = AccountRepositoryFake(account)
    user_id = account.user_id if display_name is None else uuid4()

    with pytest.raises(AppAccountMissingError):
        asyncio.run(GetSettingsUseCase(accounts, UnitOfWorkSpy()).execute(user_id, "ru"))
