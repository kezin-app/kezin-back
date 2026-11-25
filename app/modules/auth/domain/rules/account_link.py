"""Account link of BRQ-01 A12 / AC8 (auth.md §2.5; D-10).

An Apple or Google account that verifies a phone already owned by account A gets an opaque,
single-use link token valid 10 minutes. Redis keeps only the token's hash with the two accounts
and the phone; confirming it moves the provider identity to A and closes the provisional
account.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID

LINK_TOKEN_TTL = timedelta(minutes=10)


@dataclass(frozen=True, slots=True)
class PendingAccountLink:
    """`auth:link:{token_hash}`: the link a token stands for.

    `from_user_id` is the provisional account the token was issued to, `to_user_id` account A,
    the owner of `phone` when the token was issued.
    """

    from_user_id: UUID
    to_user_id: UUID
    phone: str
    issued_at: datetime

    @property
    def expires_at(self) -> datetime:
        return self.issued_at + LINK_TOKEN_TTL
