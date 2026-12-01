from uuid import UUID

import pytest

from app.common.contracts.moderation_targets import ModerationTargetSnapshot
from app.modules.reports.domain.enums import TargetType
from app.modules.reports.domain.exceptions import ModerationTargetReaderRegistryError
from app.modules.reports.domain.rules.moderation_target_registry import (
    TYPES_WITH_READER,
    build_moderation_target_registry,
)


class _Reader:
    def __init__(self, *types: str) -> None:
        self.supported_types = frozenset(types)

    async def snapshot(
        self, target_type: str, target_id: UUID, viewer_id: UUID | None
    ) -> ModerationTargetSnapshot | None:
        return None


def test_every_target_type_but_platform_needs_a_reader() -> None:
    assert TYPES_WITH_READER == {t.value for t in TargetType} - {"platform"}


def test_readers_are_keyed_by_each_type_they_serve() -> None:
    users = _Reader("user", "avatar", "cover_photo")
    events = _Reader("event", "photo")
    chats = _Reader("message")
    invitations = _Reader("invitation")

    registry = build_moderation_target_registry([users, events, chats, invitations])

    assert registry == {
        "user": users,
        "avatar": users,
        "cover_photo": users,
        "event": events,
        "photo": events,
        "message": chats,
        "invitation": invitations,
    }


def test_a_type_without_a_reader_fails_naming_it() -> None:
    with pytest.raises(ModerationTargetReaderRegistryError, match=r"\['invitation', 'message'\]"):
        build_moderation_target_registry(
            [_Reader("user", "avatar", "cover_photo", "event", "photo")]
        )


def test_a_type_with_two_readers_fails() -> None:
    readers = [
        _Reader("user", "avatar", "cover_photo", "event", "photo", "message", "invitation"),
        _Reader("event"),
    ]

    with pytest.raises(ModerationTargetReaderRegistryError, match="'event' has two readers"):
        build_moderation_target_registry(readers)


@pytest.mark.parametrize("unknown", ["platform", "report", ""])
def test_a_reader_of_an_unknown_type_or_platform_fails(unknown: str) -> None:
    with pytest.raises(ModerationTargetReaderRegistryError, match="unknown target type"):
        build_moderation_target_registry([_Reader(unknown)])
