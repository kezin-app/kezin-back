import asyncio

from app.modules.users.application.use_cases.create_user_preferences import (
    CreateUserPreferencesUseCase,
)
from app.modules.users.application.use_cases.update_user_preferences import (
    UpdateUserPreferencesUseCase,
)
from app.modules.users.domain.enums import UserLanguage, UserTheme
from tests.users.fakes import UnitOfWorkSpy, UserRepositorySpy, make_user


def test_preferences_create_and_partial_update() -> None:
    async def scenario() -> None:
        user = make_user()
        repo = UserRepositorySpy({user.id: user})
        unit_of_work = UnitOfWorkSpy()
        create_use_case = CreateUserPreferencesUseCase(repo, unit_of_work)
        update_use_case = UpdateUserPreferencesUseCase(repo, unit_of_work)

        created = await create_use_case.execute(
            user.id,
            language=UserLanguage.EN,
            theme=UserTheme.SYSTEM,
            push_notifications_enabled=True,
            email_notifications_enabled=True,
            marketing_notifications_enabled=False,
        )
        updated = await update_use_case.execute(
            user.id,
            language=UserLanguage.RU,
            push_notifications_enabled=False,
        )

        assert created.theme == UserTheme.SYSTEM
        assert updated.language == UserLanguage.RU
        assert updated.theme == UserTheme.SYSTEM
        assert updated.push_notifications_enabled is False

    asyncio.run(scenario())
