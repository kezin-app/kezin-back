"""The refusal of a scanner join (BRQ-05 A13, AC16; BRQ-06 A2), read from the one join evaluator.

The scanner offers only "join and check in" on an Open event with a free seat for an eligible
user; every other case is refused with a reason, and no request or Waitlist entry is created.
`ScannerJoinRefusal` has no value for a frozen event, the organizer or a suspended account: they
answer `RESTRICTION_NOT_MET` (D-P1, D-P2). A Private Event without a join right answers
`JOIN_RIGHT_REQUIRED` (BRQ-05 A13 "refused with the reason"). On a Private Event an organizer
block answers the same, so a block is never revealed; on a Public Event it stays
`RESTRICTION_NOT_MET`.
"""

from app.common.contracts.scanner_join import ScannerJoinRefusal
from app.modules.participations.domain.rules.join_rules import JoinMode, JoinRefusal, JoinVerdict

_REFUSAL = {
    JoinRefusal.STARTED: ScannerJoinRefusal.EVENT_STARTED,
    JoinRefusal.PHONE_VERIFICATION_REQUIRED: ScannerJoinRefusal.PHONE_VERIFICATION_REQUIRED,
    JoinRefusal.RISK_ACKNOWLEDGMENT_REQUIRED: ScannerJoinRefusal.RISK_ACKNOWLEDGMENT_REQUIRED,
    JoinRefusal.GENDER_NOT_DECLARED: ScannerJoinRefusal.GENDER_NOT_DECLARED,
    JoinRefusal.JOIN_RIGHT_REQUIRED: ScannerJoinRefusal.JOIN_RIGHT_REQUIRED,
}


def scanner_join_refusal(verdict: JoinVerdict, *, private: bool) -> ScannerJoinRefusal | None:
    """The first refusal in the evaluator's order, then the policy (an Approval event or a
    restricted user), then the seats."""
    if private and verdict.refusal is JoinRefusal.BLOCKED_BY_ORGANIZER:
        return ScannerJoinRefusal.JOIN_RIGHT_REQUIRED
    if verdict.refusal is not None:
        return _REFUSAL.get(verdict.refusal, ScannerJoinRefusal.RESTRICTION_NOT_MET)
    if verdict.mode is JoinMode.REQUEST:
        return ScannerJoinRefusal.APPROVAL_ONLY
    if verdict.full:
        return ScannerJoinRefusal.EVENT_FULL
    return None
