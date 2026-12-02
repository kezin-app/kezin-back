from collections.abc import AsyncGenerator, Callable
from contextlib import AbstractAsyncContextManager
from typing import Any, Protocol

from fastapi import Request
from sqlalchemy import MetaData
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.pool import NullPool

from app.common.after_commit import discard_after_commit, run_after_commit

NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


class UnitOfWork(Protocol):
    async def commit(self) -> None: ...

    async def rollback(self) -> None: ...


class SqlAlchemyUnitOfWork:
    """Commits the request's session, then runs its after-commit callbacks
    (`app/common/after_commit.py`); a rollback or a failed commit drops them."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def commit(self) -> None:
        try:
            await self._session.commit()
        except BaseException:
            discard_after_commit(self._session)
            raise
        await run_after_commit(self._session)

    async def rollback(self) -> None:
        discard_after_commit(self._session)
        await self._session.rollback()


def create_engine(
    database_url_async: str,
    *,
    connect_timeout: float,
    pool_size: int | None = None,
) -> AsyncEngine:
    """Create the async engine. `pool_size` fixes the connection count (no overflow)."""
    pool_options: dict[str, Any] = (
        {} if pool_size is None else {"pool_size": pool_size, "max_overflow": 0}
    )
    return create_async_engine(
        database_url_async,
        pool_pre_ping=True,
        hide_parameters=True,
        connect_args={"timeout": connect_timeout},
        **pool_options,
    )


def create_session_maker(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker[AsyncSession](engine, class_=AsyncSession, expire_on_commit=False)


def get_engine(request: Request) -> AsyncEngine:
    return request.app.state.engine


async def get_db(request: Request) -> AsyncGenerator[AsyncSession]:
    session_maker: async_sessionmaker[AsyncSession] = request.app.state.session_maker
    async with session_maker() as session:
        yield session


def load_model_metadata() -> None:
    import app.common.idempotency.models  # noqa: F401
    import app.core.outbox.models  # noqa: F401
    import app.modules.app_configs.infrastructure.persistence.sqlalchemy_models  # noqa: F401
    import app.modules.audits.infrastructure.persistence.sqlalchemy_models  # noqa: F401
    import app.modules.auth.infrastructure.persistence.sqlalchemy_models  # noqa: F401
    import app.modules.blocks.infrastructure.persistence.sqlalchemy_models  # noqa: F401
    import app.modules.catalogs.infrastructure.persistence.sqlalchemy_models  # noqa: F401
    import app.modules.events.infrastructure.persistence.sqlalchemy_models  # noqa: F401
    import app.modules.invitations.infrastructure.persistence.sqlalchemy_models  # noqa: F401
    import app.modules.legal_documents.infrastructure.persistence.sqlalchemy_models  # noqa: F401
    import app.modules.media.infrastructure.persistence.sqlalchemy_models  # noqa: F401
    import app.modules.places.infrastructure.persistence.sqlalchemy_models  # noqa: F401
    import app.modules.reports.infrastructure.persistence.sqlalchemy_models  # noqa: F401
    import app.modules.users.infrastructure.persistence.sqlalchemy_models  # noqa: F401


class LazySessionSource:
    """Opens sessions for a caller that is handed no session (a port with no session argument,
    such as a `PersonalDataExportProvider`). The engine is created on the first call from the
    settings and opens one connection per session without pooling, so it works on whichever
    event loop the caller runs on."""

    def __init__(self, settings_for: Callable[[], Any]) -> None:
        self._settings_for = settings_for
        self._session_maker: async_sessionmaker[AsyncSession] | None = None

    def __call__(self) -> AbstractAsyncContextManager[AsyncSession]:
        if self._session_maker is None:
            settings = self._settings_for()
            self._session_maker = create_session_maker(
                create_async_engine(
                    settings.database_url_async,
                    poolclass=NullPool,
                    hide_parameters=True,
                    connect_args={"timeout": settings.database_connect_timeout},
                )
            )
        return self._session_maker()
