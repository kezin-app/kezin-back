import asyncio
import logging
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from app.common.contracts.accounts import AccountReader
from app.common.contracts.phone_challenge import (
    PhoneChallengeDeliveryFailed,
    PhoneChallengeNoPhone,
)
from app.common.exceptions.base import DependencyUnavailableError
from app.modules.auth.application.use_cases.send_phone_challenge import SendPhoneChallengeUseCase
from app.modules.auth.infrastructure.integrations.hmac_otp_code_hasher import HmacOtpCodeHasher
from tests.auth.fakes import InMemoryAuthRepository, InMemoryPhoneChallengeStore, SmsProviderSpy

NOW = datetime(2026, 11, 29, 9, 0, tzinfo=UTC)
PHONE = "+77011234567"
HASHER = HmacOtpCodeHasher("synthetic-hmac-key-of-at-least-32-bytes")


class _Languages:
    def __init__(self, languages: dict) -> None:  # type: ignore[type-arg]
        self.languages = languages

    async def get_languages(self, user_ids):  # type: ignore[no-untyped-def]
        return {
            user_id: self.languages[user_id] for user_id in user_ids if user_id in self.languages
        }


def _use_case(repository, store, sms, languages=None, *, dev_otp_code=None):  # type: ignore[no-untyped-def]
    return SendPhoneChallengeUseCase(
        repository,
        _Languages(languages or {}),  # type: ignore[arg-type]
        store,
        HASHER,
        sms,
        code_generator=lambda: "246810",
        dev_otp_code=dev_otp_code,
        clock=lambda: NOW,
    )


def _with_phone(user_id):  # type: ignore[no-untyped-def]
    repository = InMemoryAuthRepository()
    repository.phones[user_id] = PHONE
    return repository


def test_the_code_goes_to_the_registered_phone_and_only_its_hash_is_kept() -> None:
    user_id = uuid4()
    store, sms = InMemoryPhoneChallengeStore(), SmsProviderSpy()

    challenge = asyncio.run(_use_case(_with_phone(user_id), store, sms).execute(user_id))

    (message,) = sms.messages
    assert message.phone_number == PHONE
    assert "246810" in message.text
    record = store.records[challenge.challenge_id]
    assert record.user_id == user_id
    assert record.attempts_left == 5
    assert record.code_hash == HASHER.hash("246810") != "246810"
    assert challenge.expires_at == NOW + timedelta(minutes=30)


def test_the_text_uses_the_language_of_the_account_owner() -> None:
    user_id = uuid4()
    sms = SmsProviderSpy()

    asyncio.run(
        _use_case(
            _with_phone(user_id), InMemoryPhoneChallengeStore(), sms, {user_id: "kk"}
        ).execute(user_id)
    )

    assert "Kezin коды: 246810" in sms.messages[0].text


def test_the_default_language_is_russian() -> None:
    user_id = uuid4()
    sms = SmsProviderSpy()

    asyncio.run(
        _use_case(_with_phone(user_id), InMemoryPhoneChallengeStore(), sms).execute(user_id)
    )

    assert "Код Kezin: 246810" in sms.messages[0].text


def test_a_dev_code_replaces_the_random_one() -> None:
    user_id = uuid4()
    sms = SmsProviderSpy()

    asyncio.run(
        _use_case(
            _with_phone(user_id), InMemoryPhoneChallengeStore(), sms, dev_otp_code="111111"
        ).execute(user_id)
    )

    assert "111111" in sms.messages[0].text


def test_an_account_without_a_phone_sends_nothing() -> None:
    store, sms = InMemoryPhoneChallengeStore(), SmsProviderSpy()

    with pytest.raises(PhoneChallengeNoPhone):
        asyncio.run(_use_case(InMemoryAuthRepository(), store, sms).execute(uuid4()))

    assert store.records == {} and sms.messages == []


def test_a_provider_failure_deletes_the_record_and_names_the_delivery_failure() -> None:
    user_id = uuid4()
    store = InMemoryPhoneChallengeStore()
    sms = SmsProviderSpy(error=DependencyUnavailableError("sms"))

    with pytest.raises(PhoneChallengeDeliveryFailed):
        asyncio.run(_use_case(_with_phone(user_id), store, sms).execute(user_id))

    assert store.records == {}


def test_an_unexpected_provider_error_is_not_hidden_and_leaves_no_record() -> None:
    user_id = uuid4()
    store = InMemoryPhoneChallengeStore()

    with pytest.raises(RuntimeError):
        asyncio.run(
            _use_case(_with_phone(user_id), store, SmsProviderSpy(error=RuntimeError("x"))).execute(
                user_id
            )
        )

    assert store.records == {}


def test_a_store_failure_sends_no_sms() -> None:
    user_id = uuid4()
    store, sms = InMemoryPhoneChallengeStore(), SmsProviderSpy()
    store.fail = True

    with pytest.raises(DependencyUnavailableError):
        asyncio.run(_use_case(_with_phone(user_id), store, sms).execute(user_id))

    assert sms.messages == []


def test_logs_carry_neither_the_code_nor_the_full_phone(
    caplog: pytest.LogCaptureFixture,
) -> None:
    user_id = uuid4()
    with caplog.at_level(logging.DEBUG):
        asyncio.run(
            _use_case(
                _with_phone(user_id), InMemoryPhoneChallengeStore(), SmsProviderSpy()
            ).execute(user_id)
        )

    text = " ".join(record.getMessage() for record in caplog.records)
    assert "246810" not in text
    assert PHONE not in text
    assert "…4567" in text


def test_the_unused_account_reader_type_is_the_port() -> None:
    assert hasattr(AccountReader, "get_languages")
