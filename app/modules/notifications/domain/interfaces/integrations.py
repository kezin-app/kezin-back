from typing import Protocol


class PushTokenCipher(Protocol):
    """Encrypts FCM tokens at rest with the app key (Decision Q-NOTIFICATIONS-6, D-6)."""

    def encrypt(self, token: str) -> bytes:
        """The ciphertext with the id of the key that made it, so older keys still decrypt."""
        ...

    def decrypt(self, ciphertext: bytes) -> str:
        """The token, with the key named in the ciphertext. Raises `PushTokenKeyUnknownError`
        for a key id this process does not hold and `ValueError` for a ciphertext that does
        not authenticate."""
        ...


class PushTokenHasher(Protocol):
    """The lookup hash of a token: unique per token, so one token belongs to one session."""

    def hash(self, token: str) -> str:
        """64 lowercase hex characters."""
        ...
