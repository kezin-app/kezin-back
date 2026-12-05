"""Settings of the FCM push adapter, importable without firebase-admin (D-E20-1)."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class FcmSettings:
    credentials_file: str
    project_id: str
    http_timeout_seconds: float
