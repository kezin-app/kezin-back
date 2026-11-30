from collections.abc import Iterable
from pathlib import Path

from app.modules.auth.domain.interfaces.integrations import CommonPasswordProvider
from app.modules.auth.domain.rules.staff_sign_in import normalize_common_password

COMMON_PASSWORDS_PATH = (
    Path(__file__).resolve().parents[5] / "seed" / "auth" / "common_passwords.txt"
)


def read_common_passwords(path: Path = COMMON_PASSWORDS_PATH) -> frozenset[str]:
    """The case-folded entries of the bundled list; blank lines and `#` lines are skipped."""
    return _entries(path.read_text(encoding="utf-8").splitlines())


def _entries(lines: Iterable[str]) -> frozenset[str]:
    return frozenset(
        normalize_common_password(line.strip())
        for line in lines
        if line.strip() and not line.startswith("#")
    )


class FileCommonPasswordProvider(CommonPasswordProvider):
    """The offline common-password list of `seed/auth/common_passwords.txt` (DEC-C6)."""

    def __init__(self, passwords: frozenset[str]) -> None:
        if not passwords:
            raise ValueError("the common-password list is empty")
        self._passwords = passwords

    def is_common(self, password: str) -> bool:
        return normalize_common_password(password) in self._passwords
