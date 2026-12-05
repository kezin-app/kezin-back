from app.common.localization.service import DEFAULT_LOCALE, get_locale
from app.modules.reports.application.dto import AdminReplyTemplateDto
from app.modules.reports.domain.entities import ReplyTemplateRecord


def admin_reply_template(record: ReplyTemplateRecord) -> AdminReplyTemplateDto:
    """The template in the request language; a missing language falls back to the default."""
    text = record.texts.get(get_locale()) or record.texts[DEFAULT_LOCALE]
    return AdminReplyTemplateDto(
        template_id=record.id,
        purpose=record.purpose,
        outcome=record.outcome,
        title=text["title"],
        body=text["body"],
    )
