import pytest

from app.modules.incidents.domain.enums import IncidentClassification, IncidentStatus
from app.modules.incidents.domain.exceptions import (
    IncidentClosedError,
    IncidentStepsIncompleteError,
)
from app.modules.incidents.domain.rules.closing import ClosingState, closing_justification

BREACH = IncidentClassification.PERSONAL_DATA_BREACH
NOT_A_BREACH = IncidentClassification.NOT_PERSONAL_DATA_BREACH


def _state(
    status: IncidentStatus = IncidentStatus.REMEDIATED,
    classification: IncidentClassification = BREACH,
    *,
    authority_notified: bool = True,
    users_notified: bool = True,
    remediated: bool = True,
) -> ClosingState:
    return ClosingState(status, classification, authority_notified, users_notified, remediated)


def test_a_complete_breach_closes_and_keeps_no_justification() -> None:
    assert closing_justification(_state(), "Ignored for a breach") is None


@pytest.mark.parametrize("missing", ["authority_notified", "users_notified", "remediated"])
def test_a_breach_without_authority_users_or_remediation_is_incomplete(missing: str) -> None:
    flags = {"authority_notified": True, "users_notified": True, "remediated": True, missing: False}

    with pytest.raises(IncidentStepsIncompleteError):
        closing_justification(_state(**flags), None)  # type: ignore[arg-type]


@pytest.mark.parametrize("status", [s for s in IncidentStatus if s is not IncidentStatus.CLOSED])
def test_a_not_a_breach_closes_from_any_open_status_with_its_justification(
    status: IncidentStatus,
) -> None:
    state = _state(
        status,
        NOT_A_BREACH,
        authority_notified=False,
        users_notified=False,
        remediated=False,
    )

    assert closing_justification(state, "Only test accounts") == "Only test accounts"


@pytest.mark.parametrize("justification", [None, "", "   "])
def test_a_not_a_breach_without_a_justification_is_incomplete(justification: str | None) -> None:
    with pytest.raises(IncidentStepsIncompleteError):
        closing_justification(_state(IncidentStatus.OPEN, NOT_A_BREACH), justification)


def test_an_undetermined_incident_cannot_close() -> None:
    state = _state(IncidentStatus.REMEDIATED, IncidentClassification.UNDETERMINED)

    with pytest.raises(IncidentStepsIncompleteError):
        closing_justification(state, "Some justification")


@pytest.mark.parametrize("classification", list(IncidentClassification))
def test_a_closed_incident_is_never_closed_again(classification: IncidentClassification) -> None:
    with pytest.raises(IncidentClosedError):
        closing_justification(_state(IncidentStatus.CLOSED, classification), "Justification")
