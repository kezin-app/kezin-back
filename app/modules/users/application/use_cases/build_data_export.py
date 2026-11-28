import logging
from collections.abc import Mapping
from uuid import UUID

from app.common.clock import Clock, utc_now
from app.common.contracts.identity import IdentityReader, PhoneStatus
from app.common.contracts.personal_data_export import PersonalDataExportProvider
from app.common.events.jobs import JobRequest
from app.common.events.outbox import EventOutbox
from app.common.exceptions.base import DependencyUnavailableError
from app.modules.users.application.mappers.data_export_document_mapper import (
    data_export_document,
    users_export_section,
    validated_module_section,
)
from app.modules.users.domain.entities import DataExport, DataExportFile, ExportedAccount
from app.modules.users.domain.enums import DataExportStatus
from app.modules.users.domain.events import export_ready_event
from app.modules.users.domain.exceptions import AppAccountMissingError
from app.modules.users.domain.interfaces.integrations import DataExportStorage
from app.modules.users.domain.interfaces.repositories import (
    ConsentRepository,
    DataExportRepository,
)
from app.modules.users.domain.rules.data_export import (
    BUILD_DATA_EXPORT_JOB_NAME,
    EXPORT_CONTENT_TYPE,
    MAX_BUILD_ATTEMPTS,
    build_queueing_lock,
    build_retry_delay,
    export_object_key,
    link_expires_at,
)

logger = logging.getLogger(__name__)

_NO_PHONE = PhoneStatus(phone_verified=False, phone_e164=None)


class BuildDataExportUseCase:
    """`users.build_data_export` (users.md §2.8, §7; BRQ-02 S6.1-S6.2, R8, AC10).

    Runs in the job's transaction, which the worker commits. It locks the export and does
    nothing unless it is still `preparing`. For an erased account (`deleted`) it only sets the
    export `expired`: no file, no event, an INFO log. Otherwise it adds one to `attempts`, builds the document
    (the users section, then one section per registered `PersonalDataExportProvider` under
    its module key) and writes it to the private store at
    `exports/{user_id}/{export_id}.json`. Then it sets `ready`, `ready_at`, `link_expires_at`
    (ready + 7 days), `object_key` and `size_bytes`, and emits `users.export.ready`.

    When the store is down, it keeps the `attempts` increment, requests itself again through
    the outbox after a backoff (2 s doubling, capped at 300 s) and returns normally, so the
    increment commits: a raised error would roll it back. After 10 attempts it logs
    `data_export_build_gave_up` at ERROR and stops; the export stays `preparing`. Any other
    failure raises and the worker retries the run. The document is never logged.
    """

    def __init__(
        self,
        exports: DataExportRepository,
        consents: ConsentRepository,
        identities: IdentityReader,
        providers: Mapping[str, PersonalDataExportProvider],
        storage: DataExportStorage,
        outbox: EventOutbox,
        *,
        clock: Clock = utc_now,
    ) -> None:
        self._exports = exports
        self._consents = consents
        self._identities = identities
        self._providers = providers
        self._storage = storage
        self._outbox = outbox
        self._clock = clock

    async def execute(self, export_id: UUID) -> None:
        export = await self._exports.lock(export_id)
        if export is None or export.status is not DataExportStatus.PREPARING:
            return
        account = await self._exports.get_exported_account(export.user_id)
        if account is None:
            raise AppAccountMissingError()
        if account.is_deleted:
            # An erased account has nothing left to export: close the request, write no file.
            await self._exports.mark_expired(export_id)
            logger.info(
                "data_export_skipped_deleted_account user_id=%s export_id=%s",
                export.user_id,
                export.id,
            )
            return
        attempts = await self._exports.bump_attempts(export_id)
        body = await self._document(account)
        object_key = export_object_key(export.user_id, export.id)
        try:
            await self._storage.put_object(object_key, body, EXPORT_CONTENT_TYPE)
        except DependencyUnavailableError as error:
            await self._retry_later(export, attempts, error)
            return
        ready_at = self._clock()
        expires_at = link_expires_at(ready_at)
        await self._exports.mark_ready(
            export_id,
            DataExportFile(
                object_key=object_key,
                size_bytes=len(body),
                ready_at=ready_at,
                link_expires_at=expires_at,
            ),
        )
        await self._outbox.emit(
            export_ready_event(export, ready_at=ready_at, link_expires_at=expires_at)
        )
        logger.info(
            "data_export_built user_id=%s export_id=%s size_bytes=%s attempts=%s",
            export.user_id,
            export.id,
            len(body),
            attempts,
        )

    async def _document(self, account: ExportedAccount) -> bytes:
        user_id = account.user_id
        phone_status = (await self._identities.get_phone_status([user_id])).get(user_id, _NO_PHONE)
        users_section = users_export_section(
            account,
            consents=await self._consents.list_consent_records(user_id),
            acknowledgments=await self._consents.list_acknowledgments(user_id),
            phone_status=phone_status,
            sign_in_methods=await self._identities.get_sign_in_methods(user_id),
        )
        module_sections = {
            module: await self._module_section(module, provider, user_id)
            for module, provider in self._providers.items()
        }
        return data_export_document(users_section, module_sections)

    async def _module_section(
        self, module: str, provider: PersonalDataExportProvider, user_id: UUID
    ) -> Mapping[str, object]:
        try:
            return validated_module_section(await provider.export_user_data(user_id))
        except Exception as error:
            logger.error(
                "data_export_provider_failed module=%s user_id=%s error=%s",
                module,
                user_id,
                type(error).__name__,
            )
            raise

    async def _retry_later(
        self, export: DataExport, attempts: int, error: DependencyUnavailableError
    ) -> None:
        if attempts >= MAX_BUILD_ATTEMPTS:
            logger.error(
                "data_export_build_gave_up user_id=%s export_id=%s attempts=%s dependency=%s",
                export.user_id,
                export.id,
                attempts,
                error.dependency,
            )
            return
        retry_at = self._clock() + build_retry_delay(attempts)
        await self._outbox.request_job(
            JobRequest(
                job_name=BUILD_DATA_EXPORT_JOB_NAME,
                args={"export_id": export.id},
                schedule_at=retry_at,
                queueing_lock=build_queueing_lock(export.id, attempts + 1),
            )
        )
        logger.warning(
            "data_export_build_retry_scheduled user_id=%s export_id=%s attempts=%s "
            "dependency=%s retry_at=%s",
            export.user_id,
            export.id,
            attempts,
            error.dependency,
            retry_at.isoformat(),
        )
