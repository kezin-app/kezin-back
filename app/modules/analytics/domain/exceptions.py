from app.common.exceptions.base import ApplicationError
from app.common.responses.error_response import ErrorPresentation


class AnalyticsBatchInvalidError(ApplicationError):
    """An ingest batch breaks a rule the schema cannot express; nothing is written (BRQ-14 A10).

    `field_name` names the item field (for example `events.3.hour`); no value is echoed or logged.
    """

    # The client drops a refused batch without telling the person (A9).
    presentation = ErrorPresentation.SILENT

    def __init__(self, field_name: str) -> None:
        super().__init__(
            "ANALYTICS_BATCH_INVALID",
            {"field_errors": [{"field_name": field_name, "message": "analytics_batch_invalid"}]},
            log_context={"field": field_name},
        )
