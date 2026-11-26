import hashlib

from app.modules.auth.infrastructure.integrations.opaque_refresh_token_generator import (
    OpaqueRefreshTokenGenerator,
)


def test_refresh_tokens_are_random_and_stored_as_sha256() -> None:
    generator = OpaqueRefreshTokenGenerator()

    first = generator.generate()
    second = generator.generate()

    assert first != second
    assert len(first) >= 43
    assert generator.hash(first) == hashlib.sha256(first.encode()).hexdigest()
    assert len(generator.hash(first)) == 64
    assert generator.hash(first) != generator.hash(second)
