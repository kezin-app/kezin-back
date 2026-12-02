"""The two link formats (Decision Q-INVITATIONS-2): the public link is the event id and needs no
table; the private link carries the derived token."""

from uuid import UUID

LINK_HOST = "https://kezin.kz"


def public_event_url(event_id: UUID) -> str:
    return f"{LINK_HOST}/e/{event_id}"


def private_link_url(token: str) -> str:
    return f"{LINK_HOST}/i/{token}"
