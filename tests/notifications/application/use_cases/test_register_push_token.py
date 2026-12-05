import asyncio
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import pytest

from app.modules.notifications.application.use_cases.register_push_token import (
    RegisterPushTokenUseCase,
)
from app.modules.notifications.domain.entities import PushTokenRegistration, StoredPushToken
from app.modules.notifications.domain.enums import PushPermission, PushPlatform
from app.modules.notifications.domain.exceptions import PushTokenInvalidError

NOW = datetime(2026, 12, 5, 9, 0, tzinfo=UTC)
TOKEN = "fcm:" + "B" * 120


class _Tokens:
    def __init__(self) -> None:
        self.saved: list[dict[str, Any]] = []

    async def save_for_session(self, **values: Any) -> StoredPushToken:
        self.saved.append(values)
        return StoredPushToken(
            id=uuid4(),
            user_id=values["user_id"],
            session_id=values["session_id"],
            platform=values["platform"],
            language=values["language"],
            permission=values["permission"],
            created_at=values["now"],
            updated_at=values["now"],
        )

    async def delete_for_session(self, session_id: Any) -> bool:
        raise AssertionError("not used")


class _Cipher:
    def encrypt(self, token: str) -> bytes:
        return b"sealed:" + token[::-1].encode()

    def decrypt(self, ciphertext: bytes) -> str:
        raise AssertionError("not used")


class _Hasher:
    def hash(self, token: str) -> str:
        return "h" * 64


class _UnitOfWork:
    def __init__(self) -> None:
        self.commits = 0

    async def commit(self) -> None:
        self.commits += 1

    async def rollback(self) -> None:
        raise AssertionError("not used")


def _registration(token: str = TOKEN) -> PushTokenRegistration:
    return PushTokenRegistration(
        user_id=uuid4(),
        session_id=uuid4(),
        token=token,
        platform=PushPlatform.IOS,
        language="kk",
        permission=PushPermission.DENIED,
    )


def test_the_token_is_stored_encrypted_and_hashed_for_the_session() -> None:
    tokens, unit_of_work = _Tokens(), _UnitOfWork()
    registration = _registration()

    stored = asyncio.run(
        RegisterPushTokenUseCase(
            tokens, _Cipher(), _Hasher(), unit_of_work, clock=lambda: NOW
        ).execute(registration)
    )

    [saved] = tokens.saved
    assert saved["session_id"] == registration.session_id
    assert saved["token_ciphertext"] == b"sealed:" + TOKEN[::-1].encode()
    assert saved["token_hash"] == "h" * 64
    assert TOKEN not in repr(saved)
    assert unit_of_work.commits == 1
    assert stored.permission is PushPermission.DENIED
    assert stored.language == "kk"


def test_a_malformed_token_is_refused_without_writing() -> None:
    tokens, unit_of_work = _Tokens(), _UnitOfWork()

    with pytest.raises(PushTokenInvalidError) as raised:
        asyncio.run(
            RegisterPushTokenUseCase(tokens, _Cipher(), _Hasher(), unit_of_work).execute(
                _registration("not a valid token at all")
            )
        )

    assert raised.value.code == "PUSH_TOKEN_INVALID"
    assert "not a valid token" not in repr(raised.value.details)
    assert tokens.saved == []
    assert unit_of_work.commits == 0


def test_the_registration_repr_never_shows_the_token() -> None:
    assert TOKEN not in repr(_registration())
