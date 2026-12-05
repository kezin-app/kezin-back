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


class LegalDocumentTextsMissingError(ApplicationError):
    """The kk or the ru text is missing."""

    def __init__(self) -> None:
        super().__init__("LEGAL_DOCUMENT_TEXTS_MISSING")


class LegalDocumentNoticeTooShortError(ApplicationError):
    """`effective_at` is less than 10 calendar days away."""

    def __init__(self) -> None:
        super().__init__("LEGAL_DOCUMENT_NOTICE_TOO_SHORT")


class LegalDocumentAlreadyAnnouncedError(ApplicationError):
    """Another version of the type is already announced."""

    def __init__(self) -> None:
        super().__init__("LEGAL_DOCUMENT_ALREADY_ANNOUNCED")


class LegalDocumentNotFirstVersionError(ApplicationError):
    """The type already has an effective or announced version; a new one must be announced."""

    def __init__(self) -> None:
        super().__init__("LEGAL_DOCUMENT_NOT_FIRST_VERSION")
