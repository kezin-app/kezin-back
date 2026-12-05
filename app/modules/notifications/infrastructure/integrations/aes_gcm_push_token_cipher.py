import os
from collections.abc import Sequence

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

_NONCE_BYTES = 12
_SEPARATOR = b":"


class AesGcmPushTokenCipher:
    """AES-256-GCM with a key id (Decision Q-NOTIFICATIONS-6, D-6 key rotation).

    Ciphertext layout: `<kid>:` + 12-byte nonce + ciphertext and tag; the key id is also the
    associated data, so a ciphertext cannot be relabelled to another key. The first key encrypts;
    every key decrypts, so a rotated-out key keeps reading the rows it wrote until they are
    re-registered."""

    def __init__(self, keys: Sequence[tuple[str, bytes]]) -> None:
        if not keys:
            raise ValueError("at least one push token key is required")
        self._active_kid = keys[0][0]
        self._keys = {kid: AESGCM(key) for kid, key in keys}

    def encrypt(self, token: str) -> bytes:
        kid = self._active_kid.encode("ascii")
        nonce = os.urandom(_NONCE_BYTES)
        ciphertext = self._keys[self._active_kid].encrypt(nonce, token.encode("utf-8"), kid)
        return kid + _SEPARATOR + nonce + ciphertext

    def decrypt(self, ciphertext: bytes) -> str:
        kid, separator, body = ciphertext.partition(_SEPARATOR)
        key = self._keys.get(kid.decode("ascii", errors="replace"))
        if not separator or key is None:
            raise ValueError("push token ciphertext names an unknown key")
        nonce, sealed = body[:_NONCE_BYTES], body[_NONCE_BYTES:]
        return key.decrypt(nonce, sealed, kid).decode("utf-8")
