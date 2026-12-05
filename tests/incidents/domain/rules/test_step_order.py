"""The step-order rule, table-tested for every status × step pair (story 23-3; incidents.md §3;
SPEC DEC-I2, DEC-I4, DEC-I5, DEC-I6)."""

import pytest

from app.modules.incidents.domain.enums import (
    IncidentClassification as C,
)
from app.modules.incidents.domain.enums import (
    IncidentStatus as S,
)
from app.modules.incidents.domain.enums import (
    IncidentStepKind as K,
)
from app.modules.incidents.domain.exceptions import (
    IncidentClassificationRequiredError,
    IncidentClosedError,
    IncidentStepOrderInvalidError,
)
from app.modules.incidents.domain.rules.step_order import IncidentLifecycle, apply_step

CLOSED = "closed"
ORDER = "order"

# The authority flag each status has on the ordinary path (users_notified reached before the
# authority is covered separately, DEC-I5).
AUTHORITY_NOTIFIED_BY_STATUS = {
    S.OPEN: False,
    S.CONTAINED: False,
    S.AUTHORITY_NOTIFIED: True,
    S.USERS_NOTIFIED: True,
    S.REMEDIATED: True,
    S.CLOSED: True,
}

# Expected outcome for an incident assessed personal_data_breach: the new status, or the error.
BREACH_TABLE: dict[tuple[S, K], S | str] = {
    (S.OPEN, K.CONTAIN): S.CONTAINED,
    (S.OPEN, K.ASSESS): S.OPEN,
    (S.OPEN, K.NOTIFY_AUTHORITY): ORDER,
    (S.OPEN, K.NOTIFY_USERS): ORDER,
    (S.OPEN, K.REMEDIATE): ORDER,
    (S.OPEN, K.DOCUMENT): S.OPEN,
    (S.OPEN, K.NOTE): S.OPEN,
    (S.CONTAINED, K.CONTAIN): ORDER,
    (S.CONTAINED, K.ASSESS): S.CONTAINED,
    (S.CONTAINED, K.NOTIFY_AUTHORITY): S.AUTHORITY_NOTIFIED,
    (S.CONTAINED, K.NOTIFY_USERS): S.USERS_NOTIFIED,
    (S.CONTAINED, K.REMEDIATE): ORDER,
    (S.CONTAINED, K.DOCUMENT): S.CONTAINED,
    (S.CONTAINED, K.NOTE): S.CONTAINED,
    (S.AUTHORITY_NOTIFIED, K.CONTAIN): ORDER,
    (S.AUTHORITY_NOTIFIED, K.ASSESS): S.AUTHORITY_NOTIFIED,
    (S.AUTHORITY_NOTIFIED, K.NOTIFY_AUTHORITY): ORDER,
    (S.AUTHORITY_NOTIFIED, K.NOTIFY_USERS): S.USERS_NOTIFIED,
    (S.AUTHORITY_NOTIFIED, K.REMEDIATE): S.REMEDIATED,
    (S.AUTHORITY_NOTIFIED, K.DOCUMENT): S.AUTHORITY_NOTIFIED,
    (S.AUTHORITY_NOTIFIED, K.NOTE): S.AUTHORITY_NOTIFIED,
    (S.USERS_NOTIFIED, K.CONTAIN): ORDER,
    (S.USERS_NOTIFIED, K.ASSESS): S.USERS_NOTIFIED,
    (S.USERS_NOTIFIED, K.NOTIFY_AUTHORITY): ORDER,
    (S.USERS_NOTIFIED, K.NOTIFY_USERS): ORDER,
    (S.USERS_NOTIFIED, K.REMEDIATE): S.REMEDIATED,
    (S.USERS_NOTIFIED, K.DOCUMENT): S.USERS_NOTIFIED,
    (S.USERS_NOTIFIED, K.NOTE): S.USERS_NOTIFIED,
    (S.REMEDIATED, K.CONTAIN): ORDER,
    (S.REMEDIATED, K.ASSESS): S.REMEDIATED,
    (S.REMEDIATED, K.NOTIFY_AUTHORITY): ORDER,
    (S.REMEDIATED, K.NOTIFY_USERS): ORDER,
    (S.REMEDIATED, K.REMEDIATE): ORDER,
    (S.REMEDIATED, K.DOCUMENT): S.REMEDIATED,
    (S.REMEDIATED, K.NOTE): S.REMEDIATED,
    **{(S.CLOSED, kind): CLOSED for kind in K},
}


def _classification_for(kind: K) -> C | None:
    return C.PERSONAL_DATA_BREACH if kind is K.ASSESS else None


def test_the_table_covers_every_status_and_step_pair() -> None:
    assert set(BREACH_TABLE) == {(status, kind) for status in S for kind in K}


@pytest.mark.parametrize(("status", "kind"), sorted(BREACH_TABLE, key=str))
def test_every_status_and_step_pair(status: S, kind: K) -> None:
    lifecycle = IncidentLifecycle(
        status=status,
        classification=C.PERSONAL_DATA_BREACH,
        authority_notified=AUTHORITY_NOTIFIED_BY_STATUS[status],
    )
    expected = BREACH_TABLE[(status, kind)]

    if expected == CLOSED:
        with pytest.raises(IncidentClosedError):
            apply_step(lifecycle, kind, _classification_for(kind))
    elif expected == ORDER:
        with pytest.raises(IncidentStepOrderInvalidError):
            apply_step(lifecycle, kind, _classification_for(kind))
    else:
        transition = apply_step(lifecycle, kind, _classification_for(kind))
        assert transition.status is expected
        assert transition.sets_authority_notified is (kind is K.NOTIFY_AUTHORITY)
        assert transition.sets_users_notified is (kind is K.NOTIFY_USERS)
        assert transition.classification is _classification_for(kind)


@pytest.mark.parametrize("kind", [K.ASSESS, K.DOCUMENT, K.NOTE])
@pytest.mark.parametrize("status", [s for s in S if s is not S.CLOSED])
def test_assess_document_and_note_never_move_the_status(status: S, kind: K) -> None:
    lifecycle = IncidentLifecycle(status, C.UNDETERMINED, AUTHORITY_NOTIFIED_BY_STATUS[status])

    assert apply_step(lifecycle, kind, _classification_for(kind)).status is status


def test_users_notified_before_the_authority_keeps_the_status_and_sets_the_time() -> None:
    lifecycle = IncidentLifecycle(S.USERS_NOTIFIED, C.PERSONAL_DATA_BREACH, False)

    transition = apply_step(lifecycle, K.NOTIFY_AUTHORITY, None)

    assert transition.status is S.USERS_NOTIFIED
    assert transition.sets_authority_notified


def test_a_breach_is_not_remediated_before_the_authority_is_notified() -> None:
    lifecycle = IncidentLifecycle(S.USERS_NOTIFIED, C.PERSONAL_DATA_BREACH, False)

    with pytest.raises(IncidentStepOrderInvalidError):
        apply_step(lifecycle, K.REMEDIATE, None)


@pytest.mark.parametrize("classification", [C.UNDETERMINED, C.PERSONAL_DATA_BREACH])
def test_remediation_from_contained_needs_the_authority(classification: C) -> None:
    with pytest.raises(IncidentStepOrderInvalidError):
        apply_step(IncidentLifecycle(S.CONTAINED, classification, False), K.REMEDIATE, None)


def test_not_a_breach_is_remediated_without_the_authority() -> None:
    lifecycle = IncidentLifecycle(S.CONTAINED, C.NOT_PERSONAL_DATA_BREACH, False)

    assert apply_step(lifecycle, K.REMEDIATE, None).status is S.REMEDIATED


def test_remediation_before_containment_is_refused() -> None:
    lifecycle = IncidentLifecycle(S.OPEN, C.NOT_PERSONAL_DATA_BREACH, False)

    with pytest.raises(IncidentStepOrderInvalidError):
        apply_step(lifecycle, K.REMEDIATE, None)


@pytest.mark.parametrize("classification", [None, C.UNDETERMINED])
def test_assess_requires_a_decided_classification(classification: C | None) -> None:
    with pytest.raises(IncidentClassificationRequiredError):
        apply_step(IncidentLifecycle(S.OPEN, C.UNDETERMINED, False), K.ASSESS, classification)


def test_a_reassessment_stores_the_new_classification() -> None:
    lifecycle = IncidentLifecycle(S.CONTAINED, C.PERSONAL_DATA_BREACH, False)

    transition = apply_step(lifecycle, K.ASSESS, C.NOT_PERSONAL_DATA_BREACH)

    assert transition.classification is C.NOT_PERSONAL_DATA_BREACH
    assert transition.status is S.CONTAINED


@pytest.mark.parametrize("kind", [K.DOCUMENT, K.NOTE, K.CONTAIN])
def test_a_classification_on_another_step_is_not_stored(kind: K) -> None:
    lifecycle = IncidentLifecycle(S.OPEN, C.UNDETERMINED, False)

    assert apply_step(lifecycle, kind, C.PERSONAL_DATA_BREACH).classification is None


def test_a_closed_incident_refuses_a_step_before_any_other_check() -> None:
    lifecycle = IncidentLifecycle(S.CLOSED, C.UNDETERMINED, False)

    with pytest.raises(IncidentClosedError):
        apply_step(lifecycle, K.ASSESS, None)
