import asyncio

import pytest

from app.modules.users.application.use_cases.create_user_profile import CreateUserProfileUseCase
from app.modules.users.domain.entities import PhoneNumber
from app.modules.users.domain.exceptions import UserProfileAlreadyExistsError
from tests.users.fakes import UnitOfWorkSpy, UserRepositorySpy, make_user


def test_create_profile_marks_initial_user_data_uploaded_and_rejects_duplicate() -> None:
    async def scenario() -> None:
        user = make_user()
        repo = UserRepositorySpy({user.id: user})
        unit_of_work = UnitOfWorkSpy()
        use_case = CreateUserProfileUseCase(repo, unit_of_work)

        profile = await use_case.execute(
            user.id,
            full_name="John Smith",
            phone_number=PhoneNumber(country_code="KZ", dial_code="+7", number="7001234567"),
        )

        assert profile.full_name == "John Smith"
        assert profile.completed_at is not None
        assert unit_of_work.commits == 1
        with pytest.raises(UserProfileAlreadyExistsError):
            await use_case.execute(
                user.id,
                full_name="John Smith",
                phone_number=None,
            )

    asyncio.run(scenario())
