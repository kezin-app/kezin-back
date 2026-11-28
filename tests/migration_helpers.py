from pathlib import Path

from alembic.config import Config

PROJECT_ROOT = Path(__file__).resolve().parents[1]

# The last revision before the users template retirement (0013).
BEFORE_USERS_RETIREMENT = "0012_identity_flag_reason_length"


def alembic_config(database_url: str | None = None) -> Config:
    config = Config(PROJECT_ROOT / "alembic.ini")
    config.attributes["configure_logging"] = False
    if database_url is not None:
        config.attributes["database_url"] = database_url
    return config
