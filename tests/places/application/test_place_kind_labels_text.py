import pytest

from app.modules.places.application.texts.place_kind_labels_text import place_kind_labels_text
from app.modules.places.domain.enums import PlaceKind, PlaceSubtype

_FORBIDDEN = ("verified", "safe", "checked", "проверен", "безопас", "тексерілген", "қауіпсіз")


def test_a_label_joins_the_kind_and_the_subtype() -> None:
    assert place_kind_labels_text("nature", "park", "ru") == "Природа · парк"
    assert place_kind_labels_text("venue", "anticafe", "en") == "Venue · anti-cafe"
    assert place_kind_labels_text("nature", "lake", "kk") == "Табиғат · көл"


def test_an_unsupported_language_falls_back_to_ru() -> None:
    assert place_kind_labels_text("venue", "cafe", "de") == "Заведение · кафе"


@pytest.mark.parametrize("kind", list(PlaceKind))
@pytest.mark.parametrize("subtype", list(PlaceSubtype))
@pytest.mark.parametrize("language", ["ru", "kk", "en"])
def test_every_label_exists_and_avoids_the_forbidden_words(
    kind: PlaceKind, subtype: PlaceSubtype, language: str
) -> None:
    label = place_kind_labels_text(kind, subtype, language).lower()

    assert " · " in label
    assert not any(word in label for word in _FORBIDDEN)
