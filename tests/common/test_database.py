from app.core.database import create_engine


def test_the_engine_never_puts_sql_parameters_into_errors_or_logs() -> None:
    engine = create_engine(
        "postgresql+asyncpg://synthetic:synthetic@127.0.0.1:1/synthetic", connect_timeout=1.0
    )

    assert engine.sync_engine.hide_parameters is True
