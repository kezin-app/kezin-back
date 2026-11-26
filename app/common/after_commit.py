"""Callbacks that run only once the caller's transaction has committed (retro X6).

A use case or operation registers a callback on the request's `AsyncSession`;
`SqlAlchemyUnitOfWork.commit` runs it after a successful commit, and a rollback or a failed
commit drops it. A failing callback is logged at WARNING and never fails the request, because
the database already holds the committed state.
"""

import logging
from collections.abc import Awaitable, Callable
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.authorization.repositories import AccessStateStore

logger = logging.getLogger(__name__)

AfterCommitCallback = Callable[[], Awaitable[None]]

_AFTER_COMMIT_KEY = "after_commit_callbacks"


def register_after_commit(session: AsyncSession, callback: AfterCommitCallback) -> None:
    session.info.setdefault(_AFTER_COMMIT_KEY, []).append(callback)


def discard_after_commit(session: AsyncSession) -> None:
    session.info.pop(_AFTER_COMMIT_KEY, None)


async def run_after_commit(session: AsyncSession) -> None:
    callbacks: list[AfterCommitCallback] = session.info.pop(_AFTER_COMMIT_KEY, [])
    for callback in callbacks:
        try:
            await callback()
        except Exception as exc:
            logger.warning("after_commit_callback_failed error=%s", type(exc).__name__)


async def write_authorization_version(
    access_state: AccessStateStore, user_id: UUID, version: int
) -> None:
    """Writes a committed `authorization_version` to Redis (retro X6). A failure is logged at
    WARNING and swallowed: request validation re-syncs Redis when the database is ahead."""
    try:
        await access_state.set_authorization_version(user_id, version)
    except Exception as exc:
        logger.warning(
            "authorization_version_write_failed user_id=%s version=%s error=%s",
            user_id,
            version,
            type(exc).__name__,
        )


def register_authorization_version_write(
    session: AsyncSession, access_state: AccessStateStore, user_id: UUID, version: int
) -> None:
    async def write() -> None:
        await write_authorization_version(access_state, user_id, version)

    register_after_commit(session, write)
