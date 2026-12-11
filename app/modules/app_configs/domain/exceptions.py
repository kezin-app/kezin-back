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


class AppConfigKeyUnknownError(ApplicationError):
    """No tunable parameter has this key (keys come from module migrations only)."""

    def __init__(self) -> None:
        super().__init__("APP_CONFIG_KEY_UNKNOWN")


class ValueTypeMismatchError(ApplicationError):
    """The body does not set exactly the value column of the parameter's stored `value_type`
    (BRQ-04 S1.5, A14)."""

    presentation = ErrorPresentation.INLINE

    def __init__(self, field_name: str) -> None:
        super().__init__(
            "APP_CONFIG_VALUE_TYPE_MISMATCH",
            {
                "field_errors": [
                    {"field_name": field_name, "message": "app_config_value_type_mismatch"}
                ]
            },
        )


class MaintenanceWindowInvalidError(ApplicationError):
    """The maintenance window is half set, not ordered, already over or longer than 7 days
    (BRQ-01 R19; CA-1)."""

    presentation = ErrorPresentation.INLINE

    def __init__(self, field_name: str) -> None:
        super().__init__(
            "APP_CONFIG_MAINTENANCE_WINDOW_INVALID",
            {
                "field_errors": [
                    {"field_name": field_name, "message": "app_config_maintenance_window_invalid"}
                ]
            },
        )
