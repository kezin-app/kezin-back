"""The error code a refused scanner join answers with (attendances.yaml
`attendances_submit_scan`; BRQ-06 A2, AC12; BRQ-05 A13). A Private Event without a join right
arrives as `JOIN_RIGHT_REQUIRED`. An organizer block arrives as that on a Private Event and as
`RESTRICTION_NOT_MET` on a Public Event, so a block is never revealed (Decision D-A2)."""

from types import MappingProxyType
from typing import Final

from app.common.contracts.scanner_join import ScannerJoinRefusal

_REFUSAL_CODES: Final = MappingProxyType(
    {
        ScannerJoinRefusal.EVENT_STARTED: "SCAN_JOIN_EVENT_STARTED",
        ScannerJoinRefusal.APPROVAL_ONLY: "SCAN_JOIN_APPROVAL_ONLY",
        ScannerJoinRefusal.RESTRICTION_NOT_MET: "EVENT_RESTRICTION_NOT_MET",
        ScannerJoinRefusal.GENDER_NOT_DECLARED: "GENDER_NOT_DECLARED",
        ScannerJoinRefusal.EVENT_FULL: "EVENT_FULL",
        ScannerJoinRefusal.PHONE_VERIFICATION_REQUIRED: "PHONE_VERIFICATION_REQUIRED",
        ScannerJoinRefusal.JOIN_RIGHT_REQUIRED: "PRIVATE_EVENT_JOIN_RIGHT_REQUIRED",
        ScannerJoinRefusal.RISK_ACKNOWLEDGMENT_REQUIRED: "RISK_ACKNOWLEDGMENT_REQUIRED",
    }
)


def scan_join_refusal_code(refusal: ScannerJoinRefusal | None) -> str:
    """An ineligible check without a reason is treated as a restriction (never revealed)."""
    if refusal is None:
        return _REFUSAL_CODES[ScannerJoinRefusal.RESTRICTION_NOT_MET]
    return _REFUSAL_CODES[refusal]
