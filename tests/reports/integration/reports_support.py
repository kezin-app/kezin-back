"""Seeding of report cases straight into the database for the integration tests of reports."""

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.reports.infrastructure.persistence.sqlalchemy_models import (
    ModerationActionModel,
    ReportCaseModel,
    ReportCaseStatusHistoryModel,
)
from tests.integration_helpers import run_db_operation


def seed_case(
    *,
    reporter_user_id: UUID,
    target_owner_user_id: UUID | None = None,
    kind: str = "report",
    status: str = "received",
    severity: str | None = "s3",
    category: str | None = "r6",
    created_at: datetime | None = None,
    group_id: UUID | None = None,
    **columns: Any,
) -> UUID:
    """Insert one case with its `received` history row and return its id."""
    case_id = uuid4()
    created = created_at or datetime.now(UTC) - timedelta(days=3)
    number = f"KZ-{created.year}-{uuid4().int % 1_000_000:06d}"

    async def insert(session: AsyncSession) -> None:
        values: dict[str, Any] = {
            "id": case_id,
            "case_number": number,
            "kind": kind,
            "received_at": created,
            "source": "app",
            "reporter_user_id": reporter_user_id,
            "target_type": "user",
            "target_id": target_owner_user_id or uuid4(),
            "target_owner_user_id": target_owner_user_id,
            "category": category,
            "severity": severity,
            "description": "Seeded report text for the test case.",
            "status": status,
            "due_at": created + timedelta(days=20),
            "created_at": created,
            "updated_at": created,
            "group_id": group_id,
        }
        if kind == "appeal":
            values.setdefault("appeal_subject_type", "case_reply")
        values.update(columns)
        session.add(ReportCaseModel(**values))
        await session.flush()
        session.add(
            ReportCaseStatusHistoryModel(
                id=uuid4(), case_id=case_id, status="received", occurred_at=created
            )
        )
        await session.commit()

    run_db_operation(insert)
    return case_id


def answer_case(
    case_id: UUID,
    *,
    outcome: str = "action_taken",
    replied_at: datetime,
    appeal_until: datetime,
    text: str = "Thank you, we looked at your report.",
) -> None:
    """Move a seeded case through `decided` to `answered` as the moderator flows will."""

    async def write(session: AsyncSession) -> None:
        await session.execute(
            update(ReportCaseModel)
            .where(ReportCaseModel.id == case_id)
            .values(
                status="answered",
                outcome=outcome,
                reply_text=text,
                replied_at=replied_at,
                appeal_until=appeal_until,
            )
        )
        session.add(
            ReportCaseStatusHistoryModel(
                id=uuid4(),
                case_id=case_id,
                status="decided",
                occurred_at=replied_at - timedelta(hours=1),
            )
        )
        session.add(
            ReportCaseStatusHistoryModel(
                id=uuid4(), case_id=case_id, status="answered", occurred_at=replied_at
            )
        )
        await session.commit()

    run_db_operation(write)


def seed_permanent_ban(case_id: UUID, subject_user_id: UUID) -> UUID:
    action_id = uuid4()

    async def insert(session: AsyncSession) -> None:
        now = datetime.now(UTC)
        session.add(
            ModerationActionModel(
                id=action_id,
                case_id=case_id,
                actor_kind="staff",
                actor_staff_id=uuid4(),
                action_type="ban",
                target_type="user",
                target_id=subject_user_id,
                subject_user_id=subject_user_id,
                rule_code="P1",
                reason="Seeded permanent ban.",
                severity="s2",
                starts_at=now,
                ends_at=None,
            )
        )
        await session.commit()

    run_db_operation(insert)
    return action_id


def create_action(command: Any, *, now: datetime | None = None) -> UUID:
    """Run `create_moderation_action` on the real repository and outbox, commit, return the id."""
    from app.core.dependencies import build_event_registry
    from app.core.outbox.store import OutboxStore
    from app.modules.reports.application.operations.create_moderation_action_operation import (
        create_moderation_action,
    )
    from app.modules.reports.infrastructure.persistence.sqlalchemy_moderation_action_repository import (
        SqlAlchemyModerationActionRepository,
    )

    events = build_event_registry()

    async def run(session: AsyncSession) -> UUID:
        created = await create_moderation_action(
            command,
            actions=SqlAlchemyModerationActionRepository(session),
            outbox=OutboxStore(session, events),
            now=now or datetime.now(UTC),
        )
        await session.commit()
        return created.action.id

    return run_db_operation(run)


def shift_action(action_id: UUID, **columns: Any) -> None:
    """Move a stored action's clocks into the past: the only way a test advances time. Business
    columns are immutable in production code; a test rewrites them with plain SQL."""

    async def write(session: AsyncSession) -> None:
        await session.execute(
            update(ModerationActionModel)
            .where(ModerationActionModel.id == action_id)
            .values(**columns)
        )
        await session.commit()

    run_db_operation(write)


def record_reliability_decision(
    user_id: UUID, *, event_id: UUID | None = None, metric_value: int = 40, threshold: int = 50
) -> UUID:
    """Record the reliability restriction through the real `AutomatedDecisionService`."""
    from app.core.dependencies import get_automated_decision_service

    service = get_automated_decision_service()

    async def run(session: AsyncSession) -> UUID:
        decision_id = await service.record_applied(
            session,
            user_id,
            "approval_only_joining",
            "event",
            event_id or uuid4(),
            "attendance_last_10_confirmed",
            metric_value,
            threshold,
            datetime.now(UTC),
        )
        await session.commit()
        return decision_id

    return run_db_operation(run)


def seed_decision(user_id: UUID, **columns: Any) -> UUID:
    """Insert one automated decision row straight into the database."""
    from app.modules.reports.infrastructure.persistence.sqlalchemy_models import (
        AutomatedDecisionModel,
    )

    decision_id = uuid4()

    async def insert(session: AsyncSession) -> None:
        now = datetime.now(UTC)
        values: dict[str, Any] = {
            "id": decision_id,
            "user_id": user_id,
            "decision_type": "invitation_cooldown",
            "source_module": "reports",
            "metric_name": "invitation_spam_reports_30d",
            "metric_value": 3,
            "threshold": 3,
            "unit": "count",
            "status": "applied",
            "applied_at": now,
            "ends_at": now + timedelta(days=30),
            "created_at": now,
        }
        values.update(columns)
        session.add(AutomatedDecisionModel(**values))
        await session.commit()

    run_db_operation(insert)
    return decision_id


def seed_stop_word(
    term: str, *, severity: str = "clear", language: str = "ru", added_by: UUID | None = None
) -> UUID:
    from app.modules.reports.domain.rules.stop_words import normalize_text
    from app.modules.reports.infrastructure.persistence.sqlalchemy_models import StopWordModel

    word_id = uuid4()

    async def insert(session: AsyncSession) -> None:
        session.add(
            StopWordModel(
                id=word_id,
                term=term,
                normalized_term=normalize_text(term),
                language=language,
                severity=severity,
                added_by_staff_id=added_by or uuid4(),
            )
        )
        await session.commit()

    run_db_operation(insert)
    return word_id


def archive_stop_word(word_id: UUID) -> None:
    from app.modules.reports.infrastructure.persistence.sqlalchemy_models import StopWordModel

    async def write(session: AsyncSession) -> None:
        await session.execute(
            update(StopWordModel)
            .where(StopWordModel.id == word_id)
            .values(archived_at=datetime.now(UTC))
        )
        await session.commit()

    run_db_operation(write)


def seed_user() -> UUID:
    """An active app user, written on a fresh engine (safe to call several times in one test)."""
    from app.modules.users.domain.enums import UserRole, UserStatus
    from app.modules.users.infrastructure.persistence.sqlalchemy_models import UserModel
    from tests.integration_helpers import app_profile_fields

    user_id = uuid4()

    async def insert(session: AsyncSession) -> None:
        session.add(
            UserModel(
                **app_profile_fields(),
                id=user_id,
                role=UserRole.USER.value,
                status=UserStatus.ACTIVE.value,
                authorization_version=1,
                created_at=datetime.now(UTC),
            )
        )
        await session.commit()

    run_db_operation(insert)
    return user_id
