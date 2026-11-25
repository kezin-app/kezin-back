import logging
from uuid import uuid4

from app.common.exceptions.base import DependencyUnavailableError
from app.common.integrations.sms import SmsMessage, SmsReceipt
from app.core.integrations.fakes.masking import mask_digit_runs, mask_phone_number

logger = logging.getLogger(__name__)


class LoggingSmsProvider:
    """Development and test stand-in for the SMS vendor: logs the masked message and accepts it.

    `fail=True` (tests only) simulates an outage: every send raises the port's failure.
    """

    def __init__(self, *, fail: bool = False) -> None:
        self._fail = fail

    async def send(self, message: SmsMessage) -> SmsReceipt:
        if self._fail:
            raise DependencyUnavailableError("sms")
        receipt = SmsReceipt(message_id=f"fake-{uuid4()}")
        logger.info(
            "fake_sms_sent recipient=%s message_id=%s text=%r",
            mask_phone_number(message.phone_number),
            receipt.message_id,
            mask_digit_runs(message.text),
        )
        return receipt
