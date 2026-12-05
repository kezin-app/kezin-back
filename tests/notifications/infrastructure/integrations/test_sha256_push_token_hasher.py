import hashlib

from app.modules.notifications.infrastructure.integrations.sha256_push_token_hasher import (
    Sha256PushTokenHasher,
)


def test_the_hash_is_the_hex_sha256_of_the_token() -> None:
    digest = Sha256PushTokenHasher().hash("fcm-token-abcdefgh")

    assert digest == hashlib.sha256(b"fcm-token-abcdefgh").hexdigest()
    assert len(digest) == 64
