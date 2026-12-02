"""Audit helpers of an admin operation (BRQ-13 R6, R7; DEC-C12).

Both helpers work with whichever `AuditService` is bound, the interim logging adapter or the
audits implementation, and read the actor's `is_emergency` flag from the staff credentials.

- `audit_write` records an action in the caller's session and never commits: the entry commits or
  rolls back with the operation. The audits implementation holds a global advisory lock from the
  insert until the commit, so a use case calls it last, after every other write and read of the
  operation, to keep the lock short.
- `audit_access` records the access entry of a read in its own session and commits it before the
  read runs, so the entry survives a read that then fails. A failure to write the entry aborts
  the request: a read that cannot be audited does not happen. It takes a second connection and,
  with the audits implementation, waits for the advisory lock, so never call it in a request
  after `audit_write` or any other write that recorded an entry on the request session.
"""

import logging
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.common.authorization.entities import StaffPrincipal
from app.common.contracts.audit import (
    AuditAccessInput,
    AuditActionInput,
    AuditActor,
    AuditService,
)
from app.common.contracts.staff_credentials import StaffCredentialReader
from app.common.exceptions.base import ForbiddenError
from app.core.database import SqlAlchemyUnitOfWork

logger = logging.getLogger(__name__)

AccessKind = Literal[
    "profile_view",
    "case_view",
    "event_view",
    "blocks_view",
    "invitation_file_view",
    "phone_search",
    "data_export",
    "deletion",
    "csv_export",
    "access_log_view",
]


@dataclass(frozen=True)
class AdminAuditContext:
    """What the helpers need: the bound audit port, a factory of the short own sessions of
    `audit_access` and the reader of the staff credentials (the emergency flag)."""

    service: AuditService
    session_maker: async_sessionmaker[AsyncSession]
    credentials: StaffCredentialReader


async def audit_actor(context: AdminAuditContext, principal: StaffPrincipal) -> AuditActor:
    """The `AuditActor` of a staff principal. A principal whose credentials are gone is refused
    (fail closed): its emergency flag cannot be known."""
    accounts = await context.credentials.get_staff_accounts([principal.user_id])
    account = accounts.get(principal.user_id)
    if account is None:
        logger.warning("audit_actor_refused reason=credentials_missing")
        raise ForbiddenError()
    return AuditActor(
        actor_kind="staff",
        actor_id=principal.user_id,
        actor_role=principal.role.value,
        session_id=principal.session_id,
        is_emergency=account.is_emergency,
    )


async def audit_write(
    context: AdminAuditContext,
    session: AsyncSession,
    principal: StaffPrincipal,
    *,
    action: str,
    module: str,
    object_type: str,
    object_id: UUID | None,
    case_id: UUID | None = None,
    rule_code: str | None = None,
    reason: str | None = None,
    evidence_ref: str | None = None,
    authority_order_ref: str | None = None,
    details: Mapping[str, Any] | None = None,
) -> UUID:
    """Record the action of a write in the caller's `session`; the caller commits. Call it last."""
    entry = AuditActionInput(
        actor=await audit_actor(context, principal),
        action=action,
        module=module,
        object_type=object_type,
        object_id=object_id,
        case_id=case_id,
        rule_code=rule_code,
        reason=reason,
        evidence_ref=evidence_ref,
        authority_order_ref=authority_order_ref,
        details=details or {},
    )
    return await context.service.record_action(session, entry)


async def audit_access(
    context: AdminAuditContext,
    principal: StaffPrincipal,
    *,
    access_kind: AccessKind,
    object_type: str,
    object_id: UUID | None,
    reason: str | None,
    case_id: UUID | None = None,
    details: Mapping[str, Any] | None = None,
) -> UUID:
    """Record the access entry of a read in its own unit of work and commit it, before the read.

    Raises whatever the entry write raises; the read must not run then.
    """
    entry = AuditAccessInput(
        actor=await audit_actor(context, principal),
        access_kind=access_kind,
        object_type=object_type,
        object_id=object_id,
        reason=reason,
        case_id=case_id,
        details=details or {},
    )
    async with context.session_maker() as own_session:
        entry_id = await context.service.record_access(own_session, entry)
        await SqlAlchemyUnitOfWork(own_session).commit()
    return entry_id
