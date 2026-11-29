"""The client update state (BRQ-01 S9.1-S9.4, R15; D-E5-1, D-E5-2).

Versions are `major.minor.patch`, compared numerically. The server never refuses an old client
(Q-APPCONFIG-1): the state only tells the client what to show.
"""

import re
from enum import StrEnum
from typing import Final

_SEMVER: Final = re.compile(r"^(\d+)\.(\d+)\.(\d+)$", re.ASCII)
WEB_PLATFORM: Final = "web"

Version = tuple[int, int, int]


class UpdateState(StrEnum):
    NONE = "none"
    OPTIONAL = "optional"
    MANDATORY = "mandatory"


def parse_version(value: str) -> Version:
    """Raises `ValueError` when `value` is not `major.minor.patch`."""
    match = _SEMVER.fullmatch(value)
    if match is None:
        raise ValueError(f"not a version: {value!r}")
    major, minor, patch = match.groups()
    return int(major), int(minor), int(patch)


def parse_version_or_none(value: str | None) -> Version | None:
    if value is None:
        return None
    try:
        return parse_version(value)
    except ValueError:
        return None


def update_state(
    platform: str, installed: Version | None, minimum: Version, latest: Version
) -> UpdateState:
    """No installed version: `none`. Below the minimum: `mandatory`, except on the web, where
    the client only offers a refresh (D-E5-1). Below the latest: `optional`. Else `none`."""
    if installed is None:
        return UpdateState.NONE
    if installed < minimum:
        return UpdateState.OPTIONAL if platform == WEB_PLATFORM else UpdateState.MANDATORY
    if installed < latest:
        return UpdateState.OPTIONAL
    return UpdateState.NONE
