import asyncio
from uuid import uuid4

from app.modules.users.public.consent_status_reader import InterimConsentStatusReader


def test_pending_consents_are_always_false_before_the_users_epic() -> None:
    assert asyncio.run(InterimConsentStatusReader().has_pending_consents(uuid4())) is False
