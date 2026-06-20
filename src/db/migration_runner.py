from pathlib import Path
from typing import Any

from alembic import command
from alembic.config import Config

from src.db.database_url import build_database_url


PROJECT_ROOT = Path(__file__).resolve().parents[2]


def build_alembic_config(config_manager: Any) -> Config:
    alembic_config = Config(str(PROJECT_ROOT / "alembic.ini"))
    alembic_config.set_main_option(
        "script_location",
        str(PROJECT_ROOT / "migrations"),
    )
    alembic_config.attributes["database_url"] = build_database_url(config_manager)
    return alembic_config


def upgrade_database(config_manager: Any, revision: str = "head") -> None:
    command.upgrade(build_alembic_config(config_manager), revision)
