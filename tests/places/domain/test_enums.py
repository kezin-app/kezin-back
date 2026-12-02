from app.modules.places.domain.enums import PlaceKind, PlaceState, PlaceSubtype


def test_the_enums_match_the_contract_lists() -> None:
    assert {kind.value for kind in PlaceKind} == {"nature", "venue"}
    assert {state.value for state in PlaceState} == {"active", "archived"}
    assert {subtype.value for subtype in PlaceSubtype} == {
        "mountain",
        "trail",
        "park",
        "lake",
        "cafe",
        "anticafe",
        "sports_hall",
        "studio",
        "other",
    }
