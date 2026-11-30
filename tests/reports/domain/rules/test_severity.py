import pytest

from app.modules.reports.domain.enums import Category, Severity
from app.modules.reports.domain.rules.severity import default_severity


@pytest.mark.parametrize(
    ("category", "severity"),
    [
        *[(c, Severity.S1) for c in ("r1", "r2", "r3")],
        *[(c, Severity.S2) for c in ("r4", "r5", "r6", "r7", "r8", "r12", "r14", "r17")],
        *[(c, Severity.S3) for c in ("r9", "r11", "r13")],
        ("r10", Severity.S4),
        ("r15", None),
        ("r16", None),
    ],
)
def test_default_severity_follows_the_contract(category: str, severity: Severity | None) -> None:
    assert default_severity(Category(category)) == severity


def test_every_category_has_a_default() -> None:
    assert all(
        default_severity(category) is not None or category in {"r15", "r16"}
        for category in Category
    )
