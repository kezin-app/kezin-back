from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.admin.audit import AdminAuditContext, audit_write
from app.common.authorization.entities import StaffPrincipal
from app.common.clock import Clock, utc_now
from app.common.contracts.accounts import AccountReader
from app.common.contracts.people import PersonReader
from app.common.events.outbox import EventOutbox
from app.modules.reports.application.dto import AdminStopWordDto, UpdateStopWordCommand
from app.modules.reports.application.operations.build_stop_word_views_operation import (
    build_stop_word_views,
)
from app.modules.reports.domain.enums import StopWordChange
from app.modules.reports.domain.events import stop_word_changed_event
from app.modules.reports.domain.exceptions import (
    AdminReportStopWordArchivedError,
    AdminReportStopWordDuplicateError,
    AdminReportStopWordNotFoundError,
)
from app.modules.reports.domain.interfaces.repositories import StopWordRepository, UnitOfWork
from app.modules.reports.domain.interfaces.stores import StopWordCache
from app.modules.reports.domain.rules.stop_words import plan_stop_word_edit


class UpdateAdminStopWordUseCase:
    """`admin_reports_update_stop_word` (reports.admin.yaml; BRQ-04 R11, A15; BRQ-13 R6).

    Roles: super_admin, admin, moderator. Tunes a term after a legitimate text matched: the
    term, the severity or both; the language never changes. Order: lock the row
    (ADMIN_REPORT_STOP_WORD_NOT_FOUND), refuse an archived one (ADMIN_REPORT_STOP_WORD_ARCHIVED),
    plan the edit (neither field → VALIDATION_FAILED; same values → nothing is written), refuse
    an active twin of a changed term (ADMIN_REPORT_STOP_WORD_DUPLICATE), save, emit
    `reports.stop_word.changed`, audit last with the optional reason, commit, then drop this
    process's screening list. One clock reading.
    """

    def __init__(
        self,
        words: StopWordRepository,
        people: PersonReader,
        accounts: AccountReader,
        cache: StopWordCache,
        outbox: EventOutbox,
        audit: AdminAuditContext,
        session: AsyncSession,
        unit_of_work: UnitOfWork,
        clock: Clock = utc_now,
    ) -> None:
        self._words = words
        self._people = people
        self._accounts = accounts
        self._cache = cache
        self._outbox = outbox
        self._audit = audit
        self._session = session
        self._unit_of_work = unit_of_work
        self._clock = clock

    async def execute(
        self, principal: StaffPrincipal, stop_word_id: UUID, command: UpdateStopWordCommand
    ) -> AdminStopWordDto:
        changed = False
        try:
            word = await self._words.lock(stop_word_id)
            if word is None:
                raise AdminReportStopWordNotFoundError
            if word.is_archived:
                raise AdminReportStopWordArchivedError
            # Read after the lock: a later edit always stamps a later time (fingerprint).
            now = self._clock()
            edit = plan_stop_word_edit(word, term=command.term, severity=command.severity)
            if edit is not None:
                if edit.term_changed and await self._words.has_active_duplicate(
                    edit.normalized_term, word.language, exclude_id=word.id
                ):
                    raise AdminReportStopWordDuplicateError
                before = word
                word = await self._words.update(
                    word.id,
                    term=edit.term,
                    normalized_term=edit.normalized_term,
                    severity=edit.severity,
                    staff_id=principal.user_id,
                    now=now,
                )
                await self._outbox.emit(
                    stop_word_changed_event(
                        word,
                        change=StopWordChange.UPDATED,
                        actor_staff_id=principal.user_id,
                        occurred_at=now,
                    )
                )
                await audit_write(
                    self._audit,
                    self._session,
                    principal,
                    action="reports.stop_word.update",
                    module="reports",
                    object_type="stop_word",
                    object_id=word.id,
                    reason=command.reason,
                    details={
                        "language": word.language.value,
                        "term_before": before.term,
                        "term": word.term,
                        "severity_before": before.severity.value,
                        "severity": word.severity.value,
                    },
                )
                changed = True
            (view,) = await build_stop_word_views(self._people, self._accounts, [word])
            await self._unit_of_work.commit()
        except BaseException:
            await self._unit_of_work.rollback()
            raise
        if changed:
            self._cache.invalidate()
        return view
