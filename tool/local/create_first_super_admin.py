"""Create the first super_admin (and optionally the emergency account) of an environment.

One-off operations command (DEC-C7, BRQ-13 4.3, A17); it is never an HTTP route and the app does
not import it. It refuses to run while a super_admin exists. The setup links are printed once to
standard output and are neither logged nor stored in clear; give each to its owner over a channel
the operator trusts. Run it with `make create-super-admin EMAIL=...`.
"""

import argparse
import asyncio
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID, uuid4

from pydantic import EmailStr, TypeAdapter, ValidationError
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.common.admin.setup_link import AdminAppBaseUrlMissingError, SetupLinkBuilder
from app.common.clock import Clock, utc_now
from app.common.contracts.staff_credentials import StaffCredentialService, StaffEmailTaken
from app.core.config import get_settings
from app.core.database import create_engine, create_session_maker
from app.core.dependencies import build_event_registry, get_worker_access_state_store
from app.core.outbox.store import OutboxStore
from app.modules.auth.infrastructure.integrations.opaque_setup_token_generator import (
    OpaqueSetupTokenGenerator,
)
from app.modules.auth.infrastructure.persistence.sqlalchemy_repositories import (
    SqlAlchemyAuthRepository,
)
from app.modules.auth.public.staff_credential_service import AuthStaffCredentialService
from app.modules.users.infrastructure.persistence.sqlalchemy_models import UserModel

SUPER_ADMIN_ROLE = "super_admin"
DEFAULT_DISPLAY_NAME = "Super admin"
DEFAULT_EMERGENCY_DISPLAY_NAME = "Emergency admin"
DISPLAY_NAME_MIN_LENGTH = 2
DISPLAY_NAME_MAX_LENGTH = 40
CREATE_LOCK_KEY = 5_130_005
EXIT_REFUSED = 1
EXIT_USAGE = 2


class SuperAdminExistsError(Exception):
    """A super_admin already exists; later staff are created through the admin."""


@dataclass(frozen=True)
class StaffSeed:
    email: str
    display_name: str
    is_emergency: bool


@dataclass(frozen=True)
class CreatedStaff:
    user_id: UUID
    email: str
    is_emergency: bool
    setup_url: str
    expires_at: datetime


async def create_first_super_admin(
    session_maker: async_sessionmaker[AsyncSession],
    credentials: StaffCredentialService,
    links: SetupLinkBuilder,
    seeds: Sequence[StaffSeed],
    *,
    clock: Clock = utc_now,
) -> list[CreatedStaff]:
    """Create one super_admin account per seed in one transaction and return their setup links.

    Raises `SuperAdminExistsError` while a super_admin exists, `StaffEmailTaken` for a used
    e-mail and `AdminAppBaseUrlMissingError` without `ADMIN_APP_BASE_URL`; nothing is written
    then. Concurrent runs queue on an advisory lock, so only one of them can create.
    """
    links.require_configured()
    async with session_maker() as session:
        await session.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": CREATE_LOCK_KEY})
        existing = await session.execute(
            select(UserModel.id)
            .where(UserModel.role == SUPER_ADMIN_ROLE, UserModel.status != "deleted")
            .limit(1)
        )
        if existing.first() is not None:
            raise SuperAdminExistsError()
        created: list[CreatedStaff] = []
        for seed in seeds:
            user_id = uuid4()
            session.add(
                UserModel(
                    id=user_id,
                    role=SUPER_ADMIN_ROLE,
                    status="active",
                    authorization_version=1,
                    display_name=seed.display_name,
                    created_at=clock(),
                )
            )
            await session.flush()
            invite = await credentials.create_credentials(
                session, user_id, seed.email, seed.is_emergency
            )
            created.append(
                CreatedStaff(
                    user_id=user_id,
                    email=seed.email,
                    is_emergency=seed.is_emergency,
                    setup_url=links.build(invite.setup_token),
                    expires_at=invite.expires_at,
                )
            )
        await session.commit()
        return created


def parse_arguments(argv: Sequence[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="create_first_super_admin",
        description="Create the first super_admin and print its one-time setup link.",
    )
    parser.add_argument("--email", required=True, help="e-mail of the first super_admin")
    parser.add_argument("--display-name", default=DEFAULT_DISPLAY_NAME)
    parser.add_argument("--emergency-email", help="also create the emergency admin account (A17)")
    parser.add_argument("--emergency-display-name", default=DEFAULT_EMERGENCY_DISPLAY_NAME)
    return parser.parse_args(argv)


def seeds_from_arguments(arguments: argparse.Namespace) -> list[StaffSeed]:
    """The accounts to create; raises `ValueError` naming the invalid argument."""
    seeds = [StaffSeed(_email(arguments.email, "--email"), _name(arguments.display_name), False)]
    if arguments.emergency_email:
        seeds.append(
            StaffSeed(
                _email(arguments.emergency_email, "--emergency-email"),
                _name(arguments.emergency_display_name),
                True,
            )
        )
    if len({seed.email for seed in seeds}) != len(seeds):
        raise ValueError("--email and --emergency-email must differ")
    return seeds


def _email(value: str, argument: str) -> str:
    try:
        return str(TypeAdapter(EmailStr).validate_python(value.strip())).lower()
    except ValidationError as error:
        raise ValueError(f"{argument} is not a valid e-mail address") from error


def _name(value: str) -> str:
    name = value.strip()
    if not DISPLAY_NAME_MIN_LENGTH <= len(name) <= DISPLAY_NAME_MAX_LENGTH:
        raise ValueError(
            f"a display name has {DISPLAY_NAME_MIN_LENGTH} to {DISPLAY_NAME_MAX_LENGTH} characters"
        )
    return name


def print_setup_links(created: Sequence[CreatedStaff]) -> None:
    print("Super admin account created. Each setup link is shown once and is not stored.")
    for staff in created:
        kind = "emergency admin" if staff.is_emergency else "super admin"
        print(f"\n{kind}: {staff.email}")
        print(f"valid until: {staff.expires_at.isoformat()}")
        print(f"setup link: {staff.setup_url}", flush=True)


async def run(argv: Sequence[str]) -> int:
    try:
        seeds = seeds_from_arguments(parse_arguments(argv))
    except ValueError as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_USAGE
    settings = get_settings()
    engine = create_engine(settings.database_url_async, connect_timeout=10)
    try:
        events = build_event_registry()
        credentials = AuthStaffCredentialService(
            repository_for=SqlAlchemyAuthRepository,
            outbox_for=lambda session: OutboxStore(session, events),
            access_state=get_worker_access_state_store(),
            setup_tokens=OpaqueSetupTokenGenerator(),
        )
        created = await create_first_super_admin(
            create_session_maker(engine),
            credentials,
            SetupLinkBuilder(settings.admin_app_base_url),
            seeds,
        )
    except SuperAdminExistsError:
        print("refused: a super_admin already exists; nothing was changed.", file=sys.stderr)
        return EXIT_REFUSED
    except StaffEmailTaken:
        print("refused: an e-mail address is already used; nothing was changed.", file=sys.stderr)
        return EXIT_REFUSED
    except AdminAppBaseUrlMissingError as error:
        print(f"refused: {error}; nothing was changed.", file=sys.stderr)
        return EXIT_REFUSED
    finally:
        await engine.dispose()
    print_setup_links(created)
    return 0


def main() -> None:
    raise SystemExit(asyncio.run(run(sys.argv[1:])))


if __name__ == "__main__":
    main()
