"""The order of the stored versions of a platform (BRQ-01 S9.3, R15).

The minimum supported version may equal the latest version but never exceed it. Versions are
compared numerically (`1.10.0` > `1.9.0`).
"""

from app.modules.app_configs.domain.exceptions import VersionOrderInvalidError
from app.modules.app_configs.domain.rules.version_gate import parse_version


def check_version_order(latest: str, minimum: str) -> None:
    """Raises `VersionOrderInvalidError` when `minimum > latest`; `ValueError` when either is not
    `major.minor.patch`."""
    if parse_version(minimum) > parse_version(latest):
        raise VersionOrderInvalidError()
