"""SMS delivery port. The vendor adapter is bound only in `app/core` (CAP-13)."""

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True, slots=True)
class SmsMessage:
    """One text message to one recipient. `phone_number` is E.164 (`+77011234567`)."""

    phone_number: str
    text: str


@dataclass(frozen=True, slots=True)
class SmsReceipt:
    """The provider accepted the message for delivery under `message_id`."""

    message_id: str


class SmsProvider(Protocol):
    """Sends one SMS.

    Returns a receipt only when the provider accepted the message. A transport failure, timeout,
    quota or provider error raises `DependencyUnavailableError("sms")`
    (`app.common.exceptions.base`); it is never reported as a receipt.
    Implementations never log the full phone number or a code contained in the text.
    """

    async def send(self, message: SmsMessage) -> SmsReceipt: ...
