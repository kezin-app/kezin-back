"""Default severity per category (reports.md §2.10; BRQ-11 S1 step 4, AC1, AC2)."""

from collections.abc import Mapping

from app.modules.reports.domain.enums import Category, Severity

C = Category

DEFAULT_SEVERITY: Mapping[Category, Severity | None] = {
    C.R1: Severity.S1,
    C.R2: Severity.S1,
    C.R3: Severity.S1,
    C.R4: Severity.S2,
    C.R5: Severity.S2,
    C.R6: Severity.S2,
    C.R7: Severity.S2,
    C.R8: Severity.S2,
    C.R9: Severity.S3,
    C.R10: Severity.S4,
    C.R11: Severity.S3,
    C.R12: Severity.S2,
    C.R13: Severity.S3,
    C.R14: Severity.S2,
    C.R15: None,
    C.R16: None,
    C.R17: Severity.S2,
}


# A review case has no category; triage and retention treat it as the lowest level.
EVENT_REVIEW_SEVERITY = Severity.S4


def default_severity(category: Category) -> Severity | None:
    """None means triage decides (R15, R16)."""
    return DEFAULT_SEVERITY[category]


_ORDER = (Severity.S1, Severity.S2, Severity.S3, Severity.S4)
REPETITION_THRESHOLD = 2


def suggested_severity(default: Severity | None, same_level_actions: int) -> Severity | None:
    """The advisory severity of R5: two actions of the default level within 12 months raise the
    next case one level (S1 stays S1). Staff set the real severity at triage."""
    if default is None:
        return None
    if same_level_actions < REPETITION_THRESHOLD:
        return default
    return _ORDER[max(_ORDER.index(default) - 1, 0)]
