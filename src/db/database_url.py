import os
from typing import Any

from sqlalchemy.engine import URL


def build_database_url(config: Any, *, database_override: str | None = None) -> URL:
    """Build one SQLAlchemy URL for application and migration runtimes."""
    db_type = str(config.get("database.db_type", "sqlite")).strip().lower()

    if db_type == "sqlite":
        sqlite_path = config.get("database.sqlite_path", "data/database.db")
        if not sqlite_path:
            raise RuntimeError("Missing required database configuration: database.sqlite_path")
        return URL.create("sqlite", database=os.path.abspath(os.fspath(sqlite_path)))

    drivers = {
        "postgresql": "postgresql",
        "mysql": "mysql+pymysql",
    }
    driver = drivers.get(db_type)
    if driver is None:
        raise RuntimeError(f"Unsupported database type: {db_type}")

    values = {
        "database.host": config.get("database.host"),
        "database.port": config.get("database.port"),
        "database.user": config.get("database.user"),
        "database.password": config.get("database.password"),
        "database.name": database_override or config.get("database.name"),
    }
    missing = [key for key, value in values.items() if value in (None, "")]
    if missing:
        raise RuntimeError(
            f"Missing required database configuration: {', '.join(missing)}"
        )

    return URL.create(
        driver,
        username=str(values["database.user"]),
        password=str(values["database.password"]),
        host=str(values["database.host"]),
        port=int(values["database.port"]),
        database=str(values["database.name"]),
    )
