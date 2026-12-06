import pytest

from app.core.config import _resolve_environment


def test_the_environment_name_is_returned_as_set(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENVIRONMENT", "test")

    assert _resolve_environment() == "test"


@pytest.mark.parametrize("value", [None, "", "   "])
def test_a_missing_or_blank_environment_is_refused(
    monkeypatch: pytest.MonkeyPatch,
    value: str | None,
) -> None:
    if value is None:
        monkeypatch.delenv("ENVIRONMENT", raising=False)
    else:
        monkeypatch.setenv("ENVIRONMENT", value)

    with pytest.raises(RuntimeError, match="ENVIRONMENT must be set"):
        _resolve_environment()
