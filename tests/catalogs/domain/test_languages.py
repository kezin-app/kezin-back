"""The language list has no table: names come from localization keys (D-E4-5), and
`seed/catalogs/languages.json` is the review source that must stay in step with them."""

import json
from pathlib import Path

import pytest

from app.common.localization.service import SUPPORTED_LOCALES, reset_locale, set_locale, translate
from app.modules.catalogs.domain.rules.languages import LANGUAGE_CODES, language_name_key

SEED = Path(__file__).resolve().parents[3] / "seed" / "catalogs" / "languages.json"


def test_the_order_is_kazakh_russian_english_other() -> None:
    assert LANGUAGE_CODES == ("kk", "ru", "en", "other")


@pytest.mark.parametrize("locale", sorted(SUPPORTED_LOCALES))
def test_localization_names_equal_the_seed_review_source(locale: str) -> None:
    seed = json.loads(SEED.read_text(encoding="utf-8"))
    assert [item["code"] for item in seed] == list(LANGUAGE_CODES)
    assert [item["position"] for item in seed] == list(range(len(LANGUAGE_CODES)))
    token = set_locale(locale)
    try:
        names = {code: translate(language_name_key(code)) for code in LANGUAGE_CODES}
    finally:
        reset_locale(token)
    assert names == {item["code"]: item["names"][locale] for item in seed}
