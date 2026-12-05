import logging
from uuid import uuid4

from app.common.exceptions.base import DependencyUnavailableError
from app.common.integrations.email import EmailMessage, EmailReceipt

logger = logging.getLogger(__name__)


def mask_email_address(address: str) -> str:
    """`staff@example.kz` becomes `s***@example.kz`: the first letter and the domain only."""
    local, separator, domain = address.partition("@")
    if not separator or not local:
        return "…"
    return f"{local[0]}***@{domain}"


class LoggingEmailProvider:
    """Development and test stand-in for the e-mail vendor: logs the masked recipient only.

    The subject and the body are never logged. `fail=True` (tests only) simulates an outage.
    """

    def __init__(self, *, fail: bool = False) -> None:
        self._fail = fail

    async def send(self, message: EmailMessage) -> EmailReceipt:
        if self._fail:
            raise DependencyUnavailableError("email")
        receipt = EmailReceipt(message_id=f"fake-{uuid4()}")
        logger.info(
            "fake_email_sent recipient=%s message_id=%s",
            mask_email_address(message.to_address),
            receipt.message_id,
        )
        return receipt
