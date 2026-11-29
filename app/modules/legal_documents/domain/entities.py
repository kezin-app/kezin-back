from dataclasses import dataclass
from datetime import datetime
from uuid import UUID


@dataclass(frozen=True)
class CurrentVersionRecord:
    """The effective version of a type and the text in the requested language."""

    document_type: str
    version: str
    effective_at: datetime
    requires_reconsent: bool
    text_id: UUID
    title: str
