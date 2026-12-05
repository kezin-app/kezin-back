from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.app_configs.domain.entities import AdminMapConfigRecord
from app.modules.app_configs.infrastructure.persistence.sqlalchemy_models import AppMapConfigModel
from app.modules.app_configs.infrastructure.persistence.sqlalchemy_repositories import (
    SINGLE_ROW_ID,
    map_config_row,
    missing_single_row,
)


def _record(row: AppMapConfigModel) -> AdminMapConfigRecord:
    return AdminMapConfigRecord(
        tile_url_template=row.tile_url_template,
        attribution_text=row.attribution_text,
        attribution_url=row.attribution_url,
        min_zoom=row.min_zoom,
        max_zoom=row.max_zoom,
        default_center_lat=row.default_center_lat,
        default_center_lng=row.default_center_lng,
        updated_at=row.updated_at,
    )


class SqlAlchemyAdminMapConfigRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get(self) -> AdminMapConfigRecord:
        return _record(await map_config_row(self._session))

    async def lock(self) -> AdminMapConfigRecord:
        return _record(await map_config_row(self._session, for_update=True))

    async def update(
        self,
        *,
        tile_url_template: str,
        attribution_text: str,
        attribution_url: str,
        min_zoom: int,
        max_zoom: int,
        default_center_lat: Decimal,
        default_center_lng: Decimal,
        staff_id: UUID,
        now: datetime,
    ) -> AdminMapConfigRecord:
        row = await self._session.scalar(
            update(AppMapConfigModel)
            .where(AppMapConfigModel.id == SINGLE_ROW_ID)
            .values(
                tile_url_template=tile_url_template,
                attribution_text=attribution_text,
                attribution_url=attribution_url,
                min_zoom=min_zoom,
                max_zoom=max_zoom,
                default_center_lat=default_center_lat,
                default_center_lng=default_center_lng,
                updated_by=staff_id,
                updated_at=now,
            )
            .returning(AppMapConfigModel)
            .execution_options(populate_existing=True)
        )
        if row is None:
            raise missing_single_row(AppMapConfigModel)
        return _record(row)
