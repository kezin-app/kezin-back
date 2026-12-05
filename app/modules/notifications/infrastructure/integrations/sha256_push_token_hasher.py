import hashlib


class Sha256PushTokenHasher:
    """SHA-256 of the token as the unique lookup key (Decision Q-NOTIFICATIONS-6). FCM tokens are
    long random values, so a plain hash cannot be reversed by guessing."""

    def hash(self, token: str) -> str:
        return hashlib.sha256(token.encode("utf-8")).hexdigest()
