import pytest

from app.common.localization.service import reset_locale, set_locale
from app.modules.reports.application.mappers.target_title_mapper import localized_target_title
from app.modules.reports.domain.enums import TargetType


@pytest.mark.parametrize(
    ("locale", "target_type", "title", "expected"),
    [
        ("ru", TargetType.AVATAR, "Photo of Arman", "Фото: Arman"),
        ("kk", TargetType.PHOTO, "Photo of Hike", "Фото: Hike"),
        ("en", TargetType.COVER_PHOTO, "Photo of Arman", "Photo of Arman"),
        ("ru", TargetType.MESSAGE, "Chat message", "Сообщение в чате"),
        ("ru", TargetType.INVITATION, "Invitation", "Приглашение"),
        ("ru", TargetType.EVENT, "Event", "Событие"),
        # What a user typed is never rewritten.
        ("ru", TargetType.EVENT, "Photo of the year", "Photo of the year"),
        ("ru", TargetType.USER, "Event", "Event"),
    ],
)
def test_only_server_made_titles_follow_the_request_language(
    locale: str, target_type: TargetType, title: str, expected: str
) -> None:
    token = set_locale(locale)
    try:
        assert localized_target_title(target_type, title) == expected
    finally:
        reset_locale(token)
