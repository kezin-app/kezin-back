from collections.abc import Sequence
from datetime import date, datetime
from typing import Any, cast
from uuid import UUID, uuid4

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import Select

from app.common.pagination.exceptions import InvalidSortKeyError
from app.common.pagination.schemas import SortingMethod
from app.modules.users.domain.entities import DataSubjectRequest, NewDataSubjectRequest
from app.modules.users.domain.enums import (
    DataSubjectRequestKind,
    DataSubjectRequestStatus,
    ReceivedVia,
)
from app.modules.users.domain.interfaces.repositories import DataSubjectRequestRepository
from app.modules.users.infrastructure.persistence.sqlalchemy_models import (
    UserDataExportModel,
    UserDataSubjectRequestModel,
    UserDeletionModel,
)

_OPEN = (
    DataSubjectRequestStatus.AWAITING_VERIFICATION.value,
    DataSubjectRequestStatus.VERIFIED.value,
)
# The due date of the job a request started: the export's or the deletion's.
_DUE_ON = func.coalesce(UserDataExportModel.due_on, UserDeletionModel.due_on)
# Sort keys of `admin_users_list_data_subject_requests` (users.admin.yaml); any other key is
# INVALID_SORT_KEY.
_SORT_COLUMNS = {"created_at": UserDataSubjectRequestModel.created_at, "due_on": _DUE_ON}


def _request(model: UserDataSubjectRequestModel, due_on: date | None = None) -> DataSubjectRequest:
    return DataSubjectRequest(
        id=model.id,
        user_id=model.user_id,
        kind=DataSubjectRequestKind(model.kind),
        status=DataSubjectRequestStatus(model.status),
        received_via=ReceivedVia(model.received_via),
        received_at=model.received_at,
        note=model.note,
        challenge_id=model.challenge_id,
        verification_sent_at=model.verification_sent_at,
        verification_expires_at=model.verification_expires_at,
        verified_at=model.verified_at,
        executed_at=model.executed_at,
        export_id=model.export_id,
        deletion_id=model.deletion_id,
        failed_attempts=model.failed_attempts,
        created_by=model.created_by,
        created_at=model.created_at,
        due_on=due_on,
    )


class SqlAlchemyDataSubjectRequestRepository(DataSubjectRequestRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def insert_request(
        self, user_id: UUID, request: NewDataSubjectRequest
    ) -> DataSubjectRequest | None:
        result = await self._session.execute(
            insert(UserDataSubjectRequestModel)
            .values(
                id=uuid4(),
                user_id=user_id,
                kind=request.kind.value,
                status=DataSubjectRequestStatus.AWAITING_VERIFICATION.value,
                received_via=request.received_via.value,
                received_at=request.received_at,
                note=request.note,
                created_by=request.created_by,
                created_at=request.created_at,
            )
            .on_conflict_do_nothing(
                index_elements=[
                    UserDataSubjectRequestModel.user_id,
                    UserDataSubjectRequestModel.kind,
                ],
                index_where=UserDataSubjectRequestModel.status.in_(_OPEN),
            )
            .returning(UserDataSubjectRequestModel)
        )
        row = result.scalar_one_or_none()
        return None if row is None else _request(row)

    async def set_challenge(
        self, request_id: UUID, *, challenge_id: UUID, sent_at: datetime, expires_at: datetime
    ) -> None:
        await self._session.execute(
            update(UserDataSubjectRequestModel)
            .where(UserDataSubjectRequestModel.id == request_id)
            .values(
                challenge_id=challenge_id,
                verification_sent_at=sent_at,
                verification_expires_at=expires_at,
            )
            .execution_options(synchronize_session=False)
        )

    async def lock_request(self, user_id: UUID, request_id: UUID) -> DataSubjectRequest | None:
        result = await self._session.execute(
            select(UserDataSubjectRequestModel)
            .where(
                UserDataSubjectRequestModel.id == request_id,
                UserDataSubjectRequestModel.user_id == user_id,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        row = result.scalar_one_or_none()
        return None if row is None else _request(row)

    async def record_failed_attempt(self, request_id: UUID) -> int:
        result = await self._session.execute(
            update(UserDataSubjectRequestModel)
            .where(UserDataSubjectRequestModel.id == request_id)
            .values(failed_attempts=UserDataSubjectRequestModel.failed_attempts + 1)
            .returning(UserDataSubjectRequestModel.failed_attempts)
            .execution_options(synchronize_session=False)
        )
        return int(result.scalar_one())

    async def mark_verified(self, request_id: UUID, now: datetime) -> None:
        await self._set_status(request_id, DataSubjectRequestStatus.VERIFIED, verified_at=now)

    async def mark_rejected(self, request_id: UUID) -> None:
        await self._set_status(request_id, DataSubjectRequestStatus.REJECTED)

    async def mark_executed(
        self,
        request_id: UUID,
        *,
        executed_at: datetime,
        export_id: UUID | None,
        deletion_id: UUID | None,
    ) -> None:
        await self._set_status(
            request_id,
            DataSubjectRequestStatus.EXECUTED,
            executed_at=executed_at,
            export_id=export_id,
            deletion_id=deletion_id,
        )

    async def _set_status(
        self, request_id: UUID, status: DataSubjectRequestStatus, **values: Any
    ) -> None:
        await self._session.execute(
            update(UserDataSubjectRequestModel)
            .where(UserDataSubjectRequestModel.id == request_id)
            .values(status=status.value, **values)
            .execution_options(synchronize_session=False)
        )

    async def list_requests(
        self,
        user_id: UUID,
        *,
        offset: int,
        limit: int,
        sort_key: str,
        sorting_method: SortingMethod,
    ) -> tuple[Sequence[DataSubjectRequest], int]:
        statement = cast(
            "Select[Any]",
            select(UserDataSubjectRequestModel, _DUE_ON.label("due_on"))
            .outerjoin(
                UserDataExportModel,
                UserDataExportModel.id == UserDataSubjectRequestModel.export_id,
            )
            .outerjoin(
                UserDeletionModel,
                UserDeletionModel.id == UserDataSubjectRequestModel.deletion_id,
            )
            .where(UserDataSubjectRequestModel.user_id == user_id),
        )
        column = _SORT_COLUMNS.get(sort_key)
        if column is None:
            raise InvalidSortKeyError(sort_key, sorted(_SORT_COLUMNS))
        direction = column.asc() if sorting_method is SortingMethod.ASC else column.desc()
        # A request without a due date is last whatever the direction.
        ordered = statement.order_by(direction.nulls_last() if sort_key == "due_on" else direction)
        tie_breaker = (
            UserDataSubjectRequestModel.id.asc()
            if sorting_method is SortingMethod.ASC
            else UserDataSubjectRequestModel.id.desc()
        )
        result = await self._session.execute(
            ordered.order_by(tie_breaker).offset(offset).limit(limit)
        )
        total = await self._session.scalar(
            select(func.count())
            .select_from(UserDataSubjectRequestModel)
            .where(UserDataSubjectRequestModel.user_id == user_id)
        )
        return [_request(row, due_on) for row, due_on in result.all()], int(total or 0)
