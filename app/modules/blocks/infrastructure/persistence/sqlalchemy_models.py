from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, DateTime, Index, UniqueConstraint, Uuid, func, text
from sqlalchemy.orm import Mapped, mapped_column

from app.common.clock import utc_now
from app.core.database import Base


class BlockModel(Base):
    """One user blocked by another (blocks.md §2.1 `block`).

    `blocker_id` and `blocked_id` are plain references to users: no foreign key crosses a module.
    A row is hard-deleted on unblock and on account deletion.
    """

    __tablename__ = "block"
    __table_args__ = (
        CheckConstraint("blocked_id <> blocker_id", name="not_self"),
        UniqueConstraint("blocker_id", "blocked_id", name="uq_block_pair"),
        Index("ix_block_blocked", "blocked_id"),
        Index("ix_block_blocker_created", "blocker_id", text("created_at DESC")),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    blocker_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    blocked_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, server_default=func.now()
    )
