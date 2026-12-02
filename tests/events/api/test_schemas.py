import pytest

from app.common.localization.service import reset_locale, set_locale
from app.modules.events.api.schemas import restriction_label
from app.modules.events.domain.entities import EventRestriction
from app.modules.events.domain.enums import RestrictionGender, RestrictionJustification

JUSTIFICATION = RestrictionJustification.AGE_APPROPRIATE_ACTIVITY


def _restriction(
    age_min: int | None = None,
    age_max: int | None = None,
    gender: RestrictionGender | None = None,
) -> EventRestriction:
    return EventRestriction(age_min, age_max, gender, JUSTIFICATION)


@pytest.mark.parametrize(
    ("restriction", "locale", "label"),
    [
        (_restriction(18, 35), "en", "18–35"),
        (_restriction(age_min=21), "en", "21+"),
        (_restriction(age_max=30), "en", "Up to 30"),
        (_restriction(gender=RestrictionGender.MALE), "en", "Men only"),
        (_restriction(gender=RestrictionGender.FEMALE), "ru", "Только для женщин"),
        (_restriction(18, 25, RestrictionGender.FEMALE), "ru", "Только для женщин, 18–25"),
        (_restriction(age_max=30), "kk", "30 жасқа дейін"),
    ],
)
def test_the_card_label_names_the_gender_then_the_age_range(
    restriction: EventRestriction, locale: str, label: str
) -> None:
    token = set_locale(locale)
    try:
        assert restriction_label(restriction) == label
    finally:
        reset_locale(token)
