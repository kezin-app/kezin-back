"""The refusal a scan answers with (BRQ-05 A13; D-A2: an organizer block is never revealed)."""

import pytest

from app.common.contracts.scanner_join import ScannerJoinRefusal
from app.modules.participations.domain.rules.join_rules import JoinMode, JoinRefusal, JoinVerdict
from app.modules.participations.domain.rules.scanner_join_rules import scanner_join_refusal


def _verdict(refusal: JoinRefusal) -> JoinVerdict:
    return JoinVerdict(refusal=refusal, mode=JoinMode.INSTANT, full=False)


@pytest.mark.parametrize(
    ("refusal", "private", "expected"),
    [
        (JoinRefusal.JOIN_RIGHT_REQUIRED, True, ScannerJoinRefusal.JOIN_RIGHT_REQUIRED),
        (JoinRefusal.BLOCKED_BY_ORGANIZER, True, ScannerJoinRefusal.JOIN_RIGHT_REQUIRED),
        (JoinRefusal.BLOCKED_BY_ORGANIZER, False, ScannerJoinRefusal.RESTRICTION_NOT_MET),
        (JoinRefusal.RESTRICTION_NOT_MET, True, ScannerJoinRefusal.RESTRICTION_NOT_MET),
    ],
)
def test_a_private_event_answers_that_an_invitation_is_needed_without_revealing_a_block(
    refusal: JoinRefusal, private: bool, expected: ScannerJoinRefusal
) -> None:
    assert scanner_join_refusal(_verdict(refusal), private=private) is expected
