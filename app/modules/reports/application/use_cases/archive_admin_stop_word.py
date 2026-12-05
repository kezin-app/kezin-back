from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.admin.audit import AdminAuditContext, audit_write
from app.common.authorization.entities import StaffPrincipal
from app.common.clock import Clock, utc_now
from app.common.contracts.accounts import AccountReader
from app.common.contracts.people import PersonReader
from app.common.events.outbox import EventOutbox
from app.modules.reports.application.dto import AdminStopWordDto
from app.modules.reports.application.operations.build_stop_word_views_operation import (
    build_stop_word_views,
)
from app.modules.reports.domain.enums import StopWordChange
from app.modules.reports.domain.events import stop_word_changed_event
from app.modules.reports.domain.exceptions import (
    AdminReportStopWordArchivedError,
    AdminReportStopWordNotFoundError,
)
from app.modules.reports.domain.interfaces.repositories import StopWordRepository, UnitOfWork
from app.modules.reports.domain.interfaces.stores import StopWordCache


class ArchiveAdminStopWordUseCase:
    """`admin_reports_archive_stop_word` (reports.admin.yaml; BRQ-04 R11, A15; BRQ-13 R6).

    Roles: super_admin, admin, moderator. Soft removal: an archived term no longer screens and
    frees its text for a new term. Order: lock the row (ADMIN_REPORT_STOP_WORD_NOT_FOUND),
    refuse an archived one (ADMIN_REPORT_STOP_WORD_ARCHIVED), archive, emit
    `reports.stop_word.changed`, audit last with the reason, commit, then drop this process's
    screening list. One clock reading.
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
        self, principal: StaffPrincipal, stop_word_id: UUID, reason: str
    ) -> AdminStopWordDto:
        try:
            word = await self._words.lock(stop_word_id)
            if word is None:
                raise AdminReportStopWordNotFoundError
            if word.is_archived:
                raise AdminReportStopWordArchivedError
            # Read after the lock: a later edit always stamps a later time (fingerprint).
            now = self._clock()
            word = await self._words.archive(word.id, staff_id=principal.user_id, now=now)
            await self._outbox.emit(
                stop_word_changed_event(
                    word,
                    change=StopWordChange.ARCHIVED,
                    actor_staff_id=principal.user_id,
                    occurred_at=now,
                )
            )
            await audit_write(
                self._audit,
                self._session,
                principal,
                action="reports.stop_word.archive",
                module="reports",
                object_type="stop_word",
                object_id=word.id,
                reason=reason,
                details={
                    "term": word.term,
                    "language": word.language.value,
                    "severity": word.severity.value,
                },
            )
            (view,) = await build_stop_word_views(self._people, self._accounts, [word])
            await self._unit_of_work.commit()
        except BaseException:
            await self._unit_of_work.rollback()
            raise
        self._cache.invalidate()
        return view
