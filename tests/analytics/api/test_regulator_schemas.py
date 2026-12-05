from decimal import Decimal

import pytest

from app.common.localization.service import reset_locale, set_locale
from app.modules.analytics.api.schemas import (
    GUEST_ESTIMATE_BASIS_KEY,
    AdminAnalyticsGuestEstimate,
)
from app.modules.analytics.application.dto import KzGuestEstimate

FORBIDDEN_WORDS = ("verified", "safe", "checked", "проверено", "безопасно")


@pytest.mark.parametrize("locale", ["en", "kk", "ru"])
def test_the_basis_is_localized_names_the_constant_and_avoids_forbidden_words(
    locale: str,
) -> None:
    token = set_locale(locale)
    try:
        estimate = AdminAnalyticsGuestEstimate.from_dto(
            KzGuestEstimate(average_daily_last_month=Decimal("3.50"), views_per_session=3)
        )
    finally:
        reset_locale(token)

    assert estimate.is_estimate is True
    assert estimate.average_daily_last_month == 3.5
    assert estimate.basis != GUEST_ESTIMATE_BASIS_KEY
    assert "(3)" in estimate.basis
    assert not any(word in estimate.basis.lower() for word in FORBIDDEN_WORDS)
