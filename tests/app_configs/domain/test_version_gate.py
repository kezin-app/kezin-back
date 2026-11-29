import pytest

from app.modules.app_configs.domain.rules.version_gate import (
    UpdateState,
    parse_version,
    parse_version_or_none,
    update_state,
)

MINIMUM = (1, 2, 0)
LATEST = (1, 4, 0)


@pytest.mark.parametrize(
    ("installed", "expected"),
    [
        (None, UpdateState.NONE),
        ((1, 1, 9), UpdateState.MANDATORY),
        ((1, 2, 0), UpdateState.OPTIONAL),
        ((1, 3, 9), UpdateState.OPTIONAL),
        ((1, 4, 0), UpdateState.NONE),
        ((2, 0, 0), UpdateState.NONE),
        ((1, 10, 0), UpdateState.NONE),
    ],
)
def test_a_store_app_is_mandatory_below_the_minimum(
    installed: tuple[int, int, int] | None, expected: UpdateState
) -> None:
    assert update_state("ios", installed, MINIMUM, LATEST) is expected
    assert update_state("android", installed, MINIMUM, LATEST) is expected


def test_the_web_is_never_mandatory() -> None:
    assert update_state("web", (1, 1, 0), MINIMUM, LATEST) is UpdateState.OPTIONAL
    assert update_state("web", (1, 3, 0), MINIMUM, LATEST) is UpdateState.OPTIONAL
    assert update_state("web", (1, 4, 0), MINIMUM, LATEST) is UpdateState.NONE


def test_a_minimum_above_the_latest_still_wins() -> None:
    assert update_state("ios", (1, 0, 0), (3, 0, 0), (2, 0, 0)) is UpdateState.MANDATORY


def test_versions_compare_numerically_not_as_text() -> None:
    assert parse_version("1.10.0") > parse_version("1.9.0")
    assert parse_version("10.0.0") > parse_version("9.99.99")


@pytest.mark.parametrize("value", ["1.0", "1.0.0.0", "a.b.c", "1.0.x", "", "01.0.0 ", "١.٠.٠"])
def test_a_malformed_version_is_refused_or_ignored(value: str) -> None:
    with pytest.raises(ValueError):
        parse_version(value)
    assert parse_version_or_none(value) is None


def test_no_version_is_none() -> None:
    assert parse_version_or_none(None) is None
