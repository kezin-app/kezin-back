import re

REVISION_ID_MAX_LENGTH = 32

_REVISION_ID_PATTERN = re.compile(r"^(?P<number>\d{4})(_[a-z0-9]+)*$")
_SLUG_SEPARATORS = re.compile(r"[^a-z0-9]+")


class InvalidRevisionIdError(ValueError):
    pass


def revision_number(revision_id: str) -> int:
    match = _REVISION_ID_PATTERN.match(revision_id)
    if match is None:
        raise InvalidRevisionIdError(
            f"Revision id {revision_id!r} does not follow the 0001_name convention."
        )
    return int(match.group("number"))


def next_revision_id(current_head: str | None, message: str | None) -> str:
    number = 1 if current_head is None else revision_number(current_head) + 1
    slug = _SLUG_SEPARATORS.sub("_", (message or "").lower()).strip("_")
    revision_id = f"{number:04d}_{slug}" if slug else f"{number:04d}"
    if len(revision_id) > REVISION_ID_MAX_LENGTH:
        raise InvalidRevisionIdError(
            f"Revision id {revision_id!r} is longer than {REVISION_ID_MAX_LENGTH} characters. "
            "Use a shorter name."
        )
    return revision_id
