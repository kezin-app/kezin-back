"""The one-time password setup link of a staff account (DEC-C5, BRQ-13 4.3).

The link is `<ADMIN_APP_BASE_URL>/#/sign-in/password-setup?token=<token>`, the route of the admin
app (hash URL: the token never reaches a server request or a `Referer`). The caller shows it once
and never logs it or stores it.
"""

from urllib.parse import quote

SETUP_PATH = "#/sign-in/password-setup"


class AdminAppBaseUrlMissingError(RuntimeError):
    """`ADMIN_APP_BASE_URL` is not set, so no setup link can be built."""

    def __init__(self) -> None:
        super().__init__("ADMIN_APP_BASE_URL must be set to build a staff setup link")


class SetupLinkBuilder:
    def __init__(self, base_url: str | None) -> None:
        self._base_url = base_url.rstrip("/") if base_url else None

    def require_configured(self) -> None:
        if self._base_url is None:
            raise AdminAppBaseUrlMissingError()

    def build(self, setup_token: str) -> str:
        if self._base_url is None:
            raise AdminAppBaseUrlMissingError()
        return f"{self._base_url}/{SETUP_PATH}?token={quote(setup_token, safe='')}"
