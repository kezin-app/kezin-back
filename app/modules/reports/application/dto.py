from dataclasses import dataclass
from datetime import date
from uuid import UUID

from app.common.pagination.schemas import PaginationMeta
from app.modules.reports.domain.enums import Category, TargetType


@dataclass(frozen=True)
class CreateReportCommand:
    target_type: TargetType
    target_id: UUID | None
    category: Category
    description: str
    evidence_media_ids: tuple[UUID, ...]
    happened_offline: bool
    offline_date: date | None
    contact_allowed: bool
    is_depicted_person: bool


@dataclass(frozen=True)
class ReportCategoryDto:
    code: Category
    label: str
    shows_emergency_hint: bool
    allows_image_rights_claim: bool


@dataclass(frozen=True)
class ReportCategoryPageDto:
    items: tuple[ReportCategoryDto, ...]
    pagination: PaginationMeta
