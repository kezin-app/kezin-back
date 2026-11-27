"""The contract's `CatalogItem` (components/common.yaml): a localized reference-data item
(category, interest, city, district), built from the `CatalogReader` value."""

from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.common.contracts.catalogs import CatalogItemValue


class CatalogItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    name: str = Field(..., description="Localized for Accept-Language.")

    @classmethod
    def from_value(cls, value: CatalogItemValue) -> CatalogItem:
        return cls(id=value.id, name=value.name)
