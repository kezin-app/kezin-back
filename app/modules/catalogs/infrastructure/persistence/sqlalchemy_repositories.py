from geoalchemy2 import Geometry
from sqlalchemy import cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.pagination.schemas import SortingMethod
from app.common.pagination.sqlalchemy import SortColumns, apply_sorting
from app.modules.catalogs.domain.entities import City
from app.modules.catalogs.infrastructure.persistence.sqlalchemy_models import CityModel

_ACTIVE = "active"
_NAME_COLUMNS = {"ru": CityModel.name_ru, "kk": CityModel.name_kk, "en": CityModel.name_en}


class SqlAlchemyCatalogRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_active_cities(
        self,
        *,
        language: str,
        sort_key: str,
        sorting_method: SortingMethod,
        offset: int,
        limit: int,
    ) -> list[City]:
        name = _NAME_COLUMNS.get(language, CityModel.name_ru)
        center = cast(CityModel.center, Geometry())
        sort_columns: SortColumns = {"position": CityModel.position, "name": name}
        statement = select(
            CityModel.id,
            CityModel.slug,
            name.label("name"),
            CityModel.is_default,
            func.ST_Y(center).label("lat"),
            func.ST_X(center).label("lng"),
        ).where(CityModel.state == _ACTIVE)
        statement = apply_sorting(
            statement, sort_key=sort_key, sorting_method=sorting_method, sort_columns=sort_columns
        )
        rows = await self._session.execute(
            statement.order_by(CityModel.slug).offset(offset).limit(limit)
        )
        return [
            City(
                id=row.id,
                slug=row.slug,
                name=row.name,
                is_default=row.is_default,
                center_lat=float(row.lat),
                center_lng=float(row.lng),
            )
            for row in rows
        ]

    async def count_active_cities(self) -> int:
        return (
            await self._session.execute(
                select(func.count()).select_from(CityModel).where(CityModel.state == _ACTIVE)
            )
        ).scalar_one()
