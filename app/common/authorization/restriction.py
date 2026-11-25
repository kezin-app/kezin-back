from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum


class SessionScope(StrEnum):
    """Value of the access token `scope` claim; a token without the claim is unrestricted."""

    FULL = "full"
    ACCOUNT_RESTRICTED = "account_restricted"


class RestrictionKind(StrEnum):
    """Value of the access token `restriction` claim of a restricted session."""

    SUSPENDED = "suspended"
    BANNED = "banned"


class RestrictionClaimDefect(StrEnum):
    MISSING = "restriction_claim_missing"
    UNKNOWN = "restriction_claim_unknown"


@dataclass(frozen=True, slots=True)
class SessionRestriction:
    """Restriction claims of a validated access token with scope `account_restricted`.

    `restriction` is the raw claim value: a missing or unknown value is kept as it is, so the
    gate can name the defect, and is treated as a ban (fail closed).
    """

    restriction: str | None
    blocked_until: datetime | None = None

    @property
    def kind(self) -> RestrictionKind | None:
        try:
            return RestrictionKind(self.restriction) if self.restriction is not None else None
        except ValueError:
            return None


@dataclass(frozen=True, slots=True)
class RestrictedSessionRejection:
    """Why a default route refuses a restricted session."""

    kind: RestrictionKind
    blocked_until: datetime | None
    defect: RestrictionClaimDefect | None


def restricted_session_rejection(
    restriction: SessionRestriction | None,
) -> RestrictedSessionRejection | None:
    """Gate decision of a route that does not allow restricted sessions (AD-18, fail closed).

    `None` means the session is unrestricted and the request may proceed.
    """
    if restriction is None:
        return None
    kind = restriction.kind
    if kind is not None:
        return RestrictedSessionRejection(kind, restriction.blocked_until, None)
    defect = (
        RestrictionClaimDefect.MISSING
        if restriction.restriction is None
        else RestrictionClaimDefect.UNKNOWN
    )
    return RestrictedSessionRejection(RestrictionKind.BANNED, restriction.blocked_until, defect)
