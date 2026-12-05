from typing import Protocol
from uuid import UUID

from app.modules.attendances.domain.rules.qr_token import QrTokenClaims


class QrTokenSigner(Protocol):
    """Makes and reads the event QR token with the server key (`ATTENDANCE_QR_SECRET`). The key
    and the token are never logged or stored."""

    def sign(self, event_id: UUID, key_version: int) -> str: ...

    def read(self, token: str) -> QrTokenClaims | None:
        """The claims of a well-formed token whose tag matches, else None."""
        ...
