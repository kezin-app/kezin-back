"""INTERIM (epic 2): what the interim users adapters answer for a port method they do not
implement yet."""

from typing import NoReturn


def not_in_interim(port_method: str) -> NoReturn:
    raise NotImplementedError(
        f"{port_method} is not implemented by the interim users adapter; "
        "it arrives with the users epic"
    )
