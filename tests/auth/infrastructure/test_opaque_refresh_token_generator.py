import hashlib

from app.modules.auth.infrastructure.integrations.opaque_refresh_token_generator import (
    OpaqueRefreshTokenGenerator,
)


def test_refresh_tokens_are_random_and_stored_as_sha256() -> None:
    service = OpaqueRefreshTokenGenerator()

    first = service.generate()
    second = service.generate()

    assert first != second
    assert len(first) >= 43
    assert service.hash(first) == hashlib.sha256(first.encode()).hexdigest()
    assert len(service.hash(first)) == 64
    assert service.hash(first) != service.hash(second)
