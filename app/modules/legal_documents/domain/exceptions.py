from app.common.exceptions.base import ApplicationError


class LegalDocumentNotFoundError(ApplicationError):
    """An unknown document id, or a draft (never public)."""

    def __init__(self) -> None:
        super().__init__("LEGAL_DOCUMENT_NOT_FOUND")
