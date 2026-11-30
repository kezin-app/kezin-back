import asyncio
import secrets

import bcrypt

from app.modules.auth.domain.interfaces.integrations import StaffPasswordHasher

BCRYPT_ROUNDS = 12


class BcryptStaffPasswordHasher(StaffPasswordHasher):
    """bcrypt hashes of staff passwords (D-10); the CPU work runs in a worker thread.

    The caller keeps passwords within 72 bytes. A malformed stored hash never matches. The dummy
    hash, made once per process from a random password, has the cost of a real one, so an unknown
    e-mail takes as long as a wrong password.
    """

    def __init__(self, *, rounds: int = BCRYPT_ROUNDS) -> None:
        if not 4 <= rounds <= 31:
            raise ValueError("bcrypt rounds must be between 4 and 31")
        self._rounds = rounds
        self._dummy_hash = bcrypt.hashpw(
            secrets.token_urlsafe(32).encode(), bcrypt.gensalt(rounds=rounds)
        )

    async def hash(self, password: str) -> str:
        return await asyncio.to_thread(self._hash, password.encode("utf-8"))

    async def verify(self, password: str, password_hash: str | None) -> bool:
        stored = self._dummy_hash if password_hash is None else password_hash.encode("utf-8")
        matches = await asyncio.to_thread(self._check, password.encode("utf-8"), stored)
        return matches and password_hash is not None

    def _hash(self, password: bytes) -> str:
        return bcrypt.hashpw(password, bcrypt.gensalt(rounds=self._rounds)).decode("ascii")

    @staticmethod
    def _check(password: bytes, stored: bytes) -> bool:
        try:
            return bcrypt.checkpw(password, stored)
        except ValueError:
            return False
