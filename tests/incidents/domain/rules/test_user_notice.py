"""`require_notice_content`: ru, kk and en texts are required and a blank one is missing; a listed
audience needs users (story 23-5; BRQ-13 S5 step 3, AC11)."""

from uuid import UUID, uuid4

import pytest

from app.modules.incidents.domain.entities import NoticeTexts
from app.modules.incidents.domain.enums import NoticeAudience
from app.modules.incidents.domain.exceptions import IncidentNoticeTextMissingError
from app.modules.incidents.domain.rules.user_notice import require_notice_content

TEXTS = NoticeTexts(ru="Текст", kk="Мәтін", en="Text")


@pytest.mark.parametrize(
    "texts",
    [
        NoticeTexts(ru="", kk="Мәтін", en="Text"),
        NoticeTexts(ru="Текст", kk="   ", en="Text"),
        NoticeTexts(ru="Текст", kk="Мәтін", en="\n\t"),
    ],
)
def test_a_blank_text_is_missing(texts: NoticeTexts) -> None:
    with pytest.raises(IncidentNoticeTextMissingError):
        require_notice_content(NoticeAudience.ALL_ACTIVE_USERS, (), texts)


def test_a_listed_audience_without_users_is_refused() -> None:
    with pytest.raises(IncidentNoticeTextMissingError):
        require_notice_content(NoticeAudience.LISTED_USERS, (), TEXTS)


@pytest.mark.parametrize(
    ("audience", "user_ids"),
    [
        (NoticeAudience.LISTED_USERS, (uuid4(),)),
        (NoticeAudience.ALL_ACTIVE_USERS, ()),
    ],
)
def test_a_complete_notice_passes(audience: NoticeAudience, user_ids: tuple[UUID, ...]) -> None:
    require_notice_content(audience, user_ids, TEXTS)
