from app.common.exceptions.base import ApplicationError
from app.common.responses.error_response import ErrorPresentation


class VersionOrderInvalidError(ApplicationError):
    """`minimum_version` is above `latest_version` (numeric semver compare; BRQ-01 R15)."""

    presentation = ErrorPresentation.INLINE

    def __init__(self) -> None:
        super().__init__(
            "APP_CONFIG_VERSION_ORDER_INVALID",
            {
                "field_errors": [
                    {
                        "field_name": "minimum_version",
                        "message": "app_config_version_order_invalid",
                    }
                ]
            },
        )


class TileUrlInvalidError(ApplicationError):
    """The tile URL template is not an `https://` URL with `{z}`, `{x}`, `{y}`, or it carries a
    user identifier placeholder (BRQ-14 S3.4, R7, AC7)."""

    presentation = ErrorPresentation.INLINE

    def __init__(self) -> None:
        super().__init__(
            "APP_CONFIG_TILE_URL_INVALID",
            {
                "field_errors": [
                    {
                        "field_name": "tile_url_template",
                        "message": "app_config_tile_url_invalid",
                    }
                ]
            },
        )


class AttributionRequiredError(ApplicationError):
    """The attribution text lacks «© OpenStreetMap contributors» (BRQ-14 R7, AC8)."""

    presentation = ErrorPresentation.INLINE

    def __init__(self) -> None:
        super().__init__(
            "APP_CONFIG_ATTRIBUTION_REQUIRED",
            {
                "field_errors": [
                    {
                        "field_name": "attribution_text",
                        "message": "app_config_attribution_required",
                    }
                ]
            },
        )
