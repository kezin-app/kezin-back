"""The contract's `ParticipationStatus` (components/common.yaml), embedded by events and
participations. One class keeps one schema name in the served OpenAPI. Trace BRQ-05 §4.6."""

from enum import StrEnum


class ParticipationStatus(StrEnum):
    GOING = "going"
    PENDING = "pending"
    DECLINED = "declined"
    EXPIRED = "expired"
    CANCELLED = "cancelled"
    LEFT = "left"
