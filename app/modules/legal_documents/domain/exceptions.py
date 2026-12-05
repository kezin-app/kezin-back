from app.common.exceptions.base import ApplicationError


class LegalDocumentNotFoundError(ApplicationError):
    """An unknown document id, or a draft (never public)."""

    def __init__(self) -> None:
        super().__init__("LEGAL_DOCUMENT_NOT_FOUND")


class LegalDocumentVersionExistsError(ApplicationError):
    """The type already has a version with this number."""

    def __init__(self) -> None:
        super().__init__("LEGAL_DOCUMENT_VERSION_EXISTS")


class LegalDocumentVersionNotIncreasingError(ApplicationError):
    """The number is not greater than every existing version of the type, drafts included."""

    def __init__(self) -> None:
        super().__init__("LEGAL_DOCUMENT_VERSION_NOT_INCREASING")


class LegalDocumentNotDraftError(ApplicationError):
    """The version has left the draft stage; its texts and state are fixed."""

    def __init__(self) -> None:
        super().__init__("LEGAL_DOCUMENT_NOT_DRAFT")
