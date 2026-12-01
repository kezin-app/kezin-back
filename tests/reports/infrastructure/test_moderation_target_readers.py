from app.core import dependencies
from app.modules.reports.domain.rules.moderation_target_registry import TYPES_WITH_READER
from app.modules.users.public.moderation_target_reader import UsersModerationTargetReader


def test_the_bound_readers_cover_every_target_type_but_platform() -> None:
    dependencies.validate_moderation_target_readers()


def test_users_serves_its_types_and_the_interim_adapters_the_rest() -> None:
    registry = dependencies.get_moderation_target_readers(session=None)  # type: ignore[arg-type]

    assert set(registry) == TYPES_WITH_READER
    assert {t for t, r in registry.items() if isinstance(r, UsersModerationTargetReader)} == {
        "user",
        "avatar",
        "cover_photo",
    }
    assert all(r.supported_types >= {t} for t, r in registry.items())
