from collections.abc import Iterable
from pathlib import Path

from app.modules.auth.domain.interfaces.integrations import CommonPasswordProvider
from app.modules.auth.domain.rules.staff_sign_in import normalize_common_password

_SEED_DIR = Path(__file__).resolve().parents[5] / "seed" / "auth"
COMMON_PASSWORDS_PATH = _SEED_DIR / "common_passwords.txt"
BREACHED_PASSWORDS_PATH = _SEED_DIR / "breached_passwords.txt"
BUNDLED_PASSWORD_LISTS = (COMMON_PASSWORDS_PATH, BREACHED_PASSWORDS_PATH)


def read_common_passwords(
    path: Path | tuple[Path, ...] = BUNDLED_PASSWORD_LISTS,
) -> frozenset[str]:
    """The case-folded entries of the bundled lists; blank lines and `#` lines are skipped."""
    paths = (path,) if isinstance(path, Path) else path
    return frozenset().union(
        *(_entries(item.read_text(encoding="utf-8").splitlines()) for item in paths)
    )


def _entries(lines: Iterable[str]) -> frozenset[str]:
    return frozenset(
        normalize_common_password(line.strip())
        for line in lines
        if line.strip() and not line.startswith("#")
    )


class FileCommonPasswordProvider(CommonPasswordProvider):
    """The offline common and breached password lists of `seed/auth` (DEC-C6)."""

    def __init__(self, passwords: frozenset[str]) -> None:
        if not passwords:
            raise ValueError("the common-password list is empty")
        self._passwords = passwords

    def is_common(self, password: str) -> bool:
        return normalize_common_password(password) in self._passwords
