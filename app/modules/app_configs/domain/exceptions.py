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
