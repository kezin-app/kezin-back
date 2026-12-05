"""Push notification port. The vendor adapter is bound only in `app/core` (CAP-13)."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Protocol


@dataclass(frozen=True, slots=True)
class PushNotification:
    """One notification for the devices of one recipient.

    `payload` is the minimized data the client needs to route the notification; it never carries
    personal data beyond identifiers the recipient may already see.
    """

    device_tokens: tuple[str, ...]
    notification_type: str
    payload: Mapping[str, str] = field(default_factory=lambda: MappingProxyType({}))
    # Additive (notifications 20-1): the localized text shown by the OS and the key a later push
    # with the same value replaces.
    title: str = ""
    body: str = ""
    collapse_key: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "device_tokens", tuple(self.device_tokens))
        object.__setattr__(self, "payload", MappingProxyType(dict(self.payload)))


@dataclass(frozen=True, slots=True)
class PushDeliveryReport:
    """Outcome per device: `accepted_count` sends, and the tokens the provider rejected as invalid."""

    accepted_count: int
    rejected_tokens: tuple[str, ...] = ()


class PushProvider(Protocol):
    """Sends one notification to every device token it lists.

    A transport failure, timeout, quota or provider error raises
    `DependencyUnavailableError("push")` (`app.common.exceptions.base`); it is never reported as a
    delivery. Implementations never log device tokens.
    """

    async def send(self, notification: PushNotification) -> PushDeliveryReport: ...
