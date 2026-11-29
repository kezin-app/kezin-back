import pytest

from app.modules.legal_documents.domain.rules.versions import latest_version, parse_version


def test_versions_compare_numerically() -> None:
    assert parse_version("1.10") > parse_version("1.9")
    assert parse_version("2.0") > parse_version("1.99")


def test_the_latest_version_is_the_numerically_highest() -> None:
    assert latest_version(["1.0", "1.9", "1.10", "1.2"]) == "1.10"
    assert latest_version([]) is None


@pytest.mark.parametrize("value", ["1", "1.0.0", "a.b", "1.", ".1", "", "1.-1", "١.٠"])
def test_a_malformed_version_is_refused(value: str) -> None:
    with pytest.raises(ValueError):
        parse_version(value)
