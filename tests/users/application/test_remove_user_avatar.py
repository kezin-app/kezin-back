import asyncio
from datetime import UTC, datetime

from app.modules.users.application.use_cases.remove_user_avatar import RemoveUserAvatarUseCase
from tests.users.fakes import AvatarStorageSpy, UnitOfWorkSpy, UserRepositorySpy, make_user


def test_remove_avatar_deletes_storage_object_and_clears_profile_fields() -> None:
    async def scenario() -> None:
        user = make_user()
        repo = UserRepositorySpy({user.id: user})
        await repo.create_profile(
            user_id=user.id, full_name="John Smith", phone_number=None, now=datetime.now(UTC)
        )
        profile_with_avatar = await repo.update_avatar(
            user_id=user.id,
            avatar_url="/uploads/avatars/avatar.png",
            avatar_object_key=f"{user.id}/avatar.png",
            now=datetime.now(UTC),
        )
        assert profile_with_avatar is not None
        storage = AvatarStorageSpy()
        use_case = RemoveUserAvatarUseCase(repo, storage, UnitOfWorkSpy())

        profile = await use_case.execute(user.id)

        assert storage.deleted_keys == [f"{user.id}/avatar.png"]
        assert profile.avatar_url is None

    asyncio.run(scenario())
