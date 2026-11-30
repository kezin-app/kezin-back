import asyncio
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from app.modules.auth.application.use_cases.get_staff_accounts import GetStaffAccountsUseCase
from tests.auth.fakes import InMemoryAuthRepository, staff_credentials

NOW = datetime(2026, 11, 29, 9, 0, tzinfo=UTC)


def test_each_account_state_and_a_user_without_credentials() -> None:
    active, invited, locked, disabled, plain = (uuid4() for _ in range(5))
    repository = InMemoryAuthRepository()
    seen = NOW - timedelta(days=1)
    repository.staff_credentials = {
        active: staff_credentials(active, email="a@example.com", last_sign_in_at=seen),
        invited: staff_credentials(invited, email="i@example.com", password_hash=None),
        locked: staff_credentials(
            locked, email="l@example.com", locked_until=NOW + timedelta(minutes=3)
        ),
        disabled: staff_credentials(
            disabled, email="d@example.com", is_emergency=True, disabled_at=NOW
        ),
    }

    result = asyncio.run(
        GetStaffAccountsUseCase(repository, clock=lambda: NOW).execute(
            [active, invited, locked, disabled, plain]
        )
    )

    assert {user_id: state.account_state for user_id, state in result.items()} == {
        active: "active",
        invited: "invited",
        locked: "locked",
        disabled: "disabled",
    }
    assert plain not in result
    assert result[active].email == "a@example.com" and result[active].last_sign_in_at == seen
    assert result[disabled].is_emergency is True


def test_no_user_ids_read_nothing() -> None:
    assert asyncio.run(GetStaffAccountsUseCase(InMemoryAuthRepository()).execute([])) == {}
