"""E-mail delivery port. The vendor adapter is bound only in `app/core` (notifications N-1)."""

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True, slots=True)
class EmailMessage:
    """One plain-text e-mail to one recipient."""

    to_address: str
    subject: str
    body: str


@dataclass(frozen=True, slots=True)
class EmailReceipt:
    """The provider accepted the message for delivery under `message_id`."""

    message_id: str


class EmailProvider(Protocol):
    """Sends one e-mail.

    Returns a receipt only when the provider accepted the message. A transport failure, timeout,
    quota or provider error raises `DependencyUnavailableError("email")`
    (`app.common.exceptions.base`); it is never reported as a receipt. Implementations never log
    the full address.
    """

    async def send(self, message: EmailMessage) -> EmailReceipt: ...
