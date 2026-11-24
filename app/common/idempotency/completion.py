import math
from typing import Any, Protocol

from app.common.idempotency.entities import IdempotencyClaim, StoredResponse
from app.common.idempotency.store import IdempotencyStore

_BODILESS_STATUS_CODES = frozenset({204, 205})


class IdempotencyUsageError(RuntimeError):
    """The idempotency mechanism is used in a way it does not support; a programming defect."""


class IdempotencyCompletion(Protocol):
    """Port a use case receives to record the response of an idempotent write.

    `record` must run before the transaction of the business write commits. It returns the
    response exactly as stored, which is what the first request and every replay answer with.
    """

    async def record(self, status_code: int, body: Any = None) -> StoredResponse: ...


def _assert_storable(value: Any, path: str = "body") -> None:
    if value is None or isinstance(value, (bool, int)):
        return
    if isinstance(value, float):
        if not math.isfinite(value):
            raise IdempotencyUsageError(f"{path} holds a non-finite number")
        return
    if isinstance(value, str):
        _assert_storable_text(value, path)
        return
    if isinstance(value, dict):
        for name, item in value.items():
            if not isinstance(name, str):
                raise IdempotencyUsageError(f"{path} has a key that is not a string")
            _assert_storable_text(name, f"{path} key")
            _assert_storable(item, f"{path}.{name}")
        return
    if isinstance(value, list):
        for index, item in enumerate(value):
            _assert_storable(item, f"{path}[{index}]")
        return
    raise IdempotencyUsageError(f"{path} holds a {type(value).__name__}, which is not JSON")


def _assert_storable_text(text: str, path: str) -> None:
    if "\x00" in text:
        raise IdempotencyUsageError(f"{path} holds a NUL character, which jsonb cannot store")
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        raise IdempotencyUsageError(f"{path} holds text that is not valid Unicode") from None


class ClaimedIdempotencyCompletion:
    """Completion of the request that claimed the key; no HTTP types."""

    def __init__(self, store: IdempotencyStore, claim: IdempotencyClaim) -> None:
        self._store = store
        self._claim = claim
        self._is_completed = False

    @property
    def is_completed(self) -> bool:
        return self._is_completed

    async def record(self, status_code: int, body: Any = None) -> StoredResponse:
        if self._is_completed:
            raise IdempotencyUsageError("the idempotent request is already completed")
        if not 200 <= status_code <= 299:
            raise IdempotencyUsageError(f"only 2xx responses are stored, got {status_code}")
        if status_code in _BODILESS_STATUS_CODES and body is not None:
            raise IdempotencyUsageError(f"a {status_code} response cannot carry a body")
        _assert_storable(body)
        stored = await self._store.complete(
            self._claim,
            StoredResponse(status_code=status_code, body=body),
        )
        self._is_completed = True
        return stored
