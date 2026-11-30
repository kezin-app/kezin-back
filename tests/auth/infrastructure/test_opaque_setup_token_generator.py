import hashlib

from app.modules.auth.infrastructure.integrations.opaque_setup_token_generator import (
    OpaqueSetupTokenGenerator,
)


def test_tokens_are_long_unique_and_url_safe() -> None:
    generator = OpaqueSetupTokenGenerator()
    tokens = {generator.generate() for _ in range(50)}

    assert len(tokens) == 50
    assert all(len(token) == 43 for token in tokens)
    assert all(token.replace("-", "").replace("_", "").isalnum() for token in tokens)


def test_the_hash_is_sha_256_hex() -> None:
    generator = OpaqueSetupTokenGenerator()

    assert generator.hash("abc") == hashlib.sha256(b"abc").hexdigest()
