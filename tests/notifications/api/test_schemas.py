from typing import get_args

from app.modules.notifications.api.schemas import NotificationServiceType
from app.modules.notifications.domain.rules.catalog import SERVICE_TYPES


def test_the_contract_service_types_are_the_catalog_service_types() -> None:
    assert list(get_args(NotificationServiceType)) == [t.value for t in SERVICE_TYPES]
