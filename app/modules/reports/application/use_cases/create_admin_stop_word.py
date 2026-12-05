from sqlalchemy.ext.asyncio import AsyncSession

from app.common.admin.audit import AdminAuditContext, audit_write
from app.common.authorization.entities import StaffPrincipal
from app.common.clock import Clock, utc_now
from app.common.contracts.accounts import AccountReader
from app.common.contracts.people import PersonReader
from app.common.events.outbox import EventOutbox
from app.modules.reports.application.dto import AdminStopWordDto, CreateStopWordCommand
from app.modules.reports.application.operations.build_stop_word_views_operation import (
    build_stop_word_views,
)
from app.modules.reports.domain.enums import StopWordChange
from app.modules.reports.domain.events import stop_word_changed_event
from app.modules.reports.domain.exceptions import AdminReportStopWordDuplicateError
from app.modules.reports.domain.interfaces.repositories import StopWordRepository, UnitOfWork
from app.modules.reports.domain.interfaces.stores import StopWordCache
from app.modules.reports.domain.rules.stop_words import normalized_term


class CreateAdminStopWordUseCase:
    """`admin_reports_create_stop_word` (reports.admin.yaml; BRQ-04 R11, S5, A15, 4.7
    stopword; BRQ-13 R3, R6).

    Roles: super_admin, admin, moderator. Order: normalize the term (Decision D-21; empty →
    VALIDATION_FAILED), refuse an active twin in the same language
    (ADMIN_REPORT_STOP_WORD_DUPLICATE; the unique index catches a race), insert, emit
    `reports.stop_word.changed`, audit last, commit, then drop this process's screening list so
    its next screen reloads it. An archived twin does not block. One clock reading.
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
        self, principal: StaffPrincipal, command: CreateStopWordCommand
    ) -> AdminStopWordDto:
        now = self._clock()
        normalized = normalized_term(command.term)
        try:
            if await self._words.has_active_duplicate(
                normalized, command.language, exclude_id=None
            ):
                raise AdminReportStopWordDuplicateError
            word = await self._words.add(
                term=command.term.strip(),
                normalized_term=normalized,
                language=command.language,
                severity=command.severity,
                staff_id=principal.user_id,
                now=now,
            )
            await self._outbox.emit(
                stop_word_changed_event(
                    word,
                    change=StopWordChange.ADDED,
                    actor_staff_id=principal.user_id,
                    occurred_at=now,
                )
            )
            await audit_write(
                self._audit,
                self._session,
                principal,
                action="reports.stop_word.create",
                module="reports",
                object_type="stop_word",
                object_id=word.id,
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
