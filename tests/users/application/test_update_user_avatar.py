import asyncio
from datetime import UTC, datetime

import pytest

from app.modules.users.application.use_cases.update_user_avatar import UpdateUserAvatarUseCase
from app.modules.users.domain.exceptions import InvalidAvatarUploadError
from tests.users.fakes import AvatarStorageSpy, UnitOfWorkSpy, UserRepositorySpy, make_user


def test_avatar_upload_validates_content_type_and_updates_profile() -> None:
    async def scenario() -> None:
        user = make_user()
        repo = UserRepositorySpy({user.id: user})
        await repo.create_profile(
            user_id=user.id, full_name="John Smith", phone_number=None, now=datetime.now(UTC)
        )
        use_case = UpdateUserAvatarUseCase(repo, AvatarStorageSpy(), UnitOfWorkSpy())

        with pytest.raises(InvalidAvatarUploadError):
            await use_case.execute(
                user.id, filename="avatar.txt", content_type="text/plain", content=b"content"
            )

        profile = await use_case.execute(
            user.id,
            filename="avatar.png",
            content_type="image/png",
            content=b"content",
        )

        assert profile.avatar_url == f"/uploads/avatars/{user.id}/avatar.png"

    asyncio.run(scenario())
