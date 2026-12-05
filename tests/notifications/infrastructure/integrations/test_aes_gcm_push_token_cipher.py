import os

import pytest

from app.modules.notifications.domain.exceptions import PushTokenKeyUnknownError
from app.modules.notifications.infrastructure.integrations.aes_gcm_push_token_cipher import (
    AesGcmPushTokenCipher,
)

TOKEN = "fcm-token:" + "A" * 150
OLD = ("k1", os.urandom(32))
NEW = ("k2", os.urandom(32))


def test_a_token_round_trips_and_is_not_in_the_ciphertext() -> None:
    cipher = AesGcmPushTokenCipher([NEW])

    ciphertext = cipher.encrypt(TOKEN)

    assert ciphertext.startswith(b"k2:")
    assert TOKEN.encode() not in ciphertext
    assert cipher.decrypt(ciphertext) == TOKEN


def test_each_encryption_uses_a_fresh_nonce() -> None:
    cipher = AesGcmPushTokenCipher([NEW])

    assert cipher.encrypt(TOKEN) != cipher.encrypt(TOKEN)


def test_after_rotation_the_old_key_still_decrypts_and_the_new_key_encrypts() -> None:
    written_before = AesGcmPushTokenCipher([OLD]).encrypt(TOKEN)
    rotated = AesGcmPushTokenCipher([NEW, OLD])

    assert rotated.decrypt(written_before) == TOKEN
    assert rotated.encrypt(TOKEN).startswith(b"k2:")


def test_an_unknown_key_id_is_refused() -> None:
    written = AesGcmPushTokenCipher([OLD]).encrypt(TOKEN)

    with pytest.raises(PushTokenKeyUnknownError):
        AesGcmPushTokenCipher([NEW]).decrypt(written)


def test_a_relabelled_ciphertext_is_refused() -> None:
    both = AesGcmPushTokenCipher([OLD, ("k3", OLD[1])])
    written = both.encrypt(TOKEN)

    with pytest.raises(ValueError, match="does not authenticate"):
        both.decrypt(b"k3" + written[2:])


def test_at_least_one_key_is_required() -> None:
    with pytest.raises(ValueError):
        AesGcmPushTokenCipher([])
