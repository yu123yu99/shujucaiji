from pathlib import Path
import logging

from sqlalchemy import create_engine, inspect, text

from src.config.config_manager import ConfigManager


PROJECT_ROOT = Path(__file__).resolve().parents[1]


class MappingConfig:
    def __init__(self, values):
        self._values = values

    def get(self, key, default=None):
        return self._values.get(key, default)


def test_database_url_builder_supports_postgres_and_sqlite(tmp_path):
    from src.db.database_url import build_database_url

    postgres_url = build_database_url(
        MappingConfig(
            {
                "database.db_type": "postgresql",
                "database.host": "db.internal",
                "database.port": 5432,
                "database.user": "platform",
                "database.password": "secret:@/",
                "database.name": "datasets",
            }
        )
    )
    sqlite_path = tmp_path / "migration.db"
    sqlite_url = build_database_url(
        MappingConfig(
            {
                "database.db_type": "sqlite",
                "database.sqlite_path": str(sqlite_path),
            }
        )
    )

    assert postgres_url.drivername == "postgresql"
    assert postgres_url.password == "secret:@/"
    assert postgres_url.database == "datasets"
    assert sqlite_url.drivername == "sqlite"
    assert Path(sqlite_url.database) == sqlite_path.resolve()


def test_db_manager_uses_shared_database_url_builder():
    source = (PROJECT_ROOT / "src" / "db" / "db_manager.py").read_text(encoding="utf-8")

    assert "from src.db.database_url import build_database_url" in source
    assert "db_url = build_database_url(self.config)" in source


def test_alembic_upgrade_creates_current_schema_and_is_idempotent(tmp_path):
    from src.db.database_url import build_database_url
    from src.db.migration_runner import upgrade_database

    database_path = tmp_path / "alembic-platform.db"
    config = ConfigManager("config.yaml")
    original_db_type = config.get("database.db_type")
    original_sqlite_path = config.get("database.sqlite_path")
    config.set("database.db_type", "sqlite")
    config.set("database.sqlite_path", str(database_path))

    try:
        upgrade_database(config)
        upgrade_database(config)

        engine = create_engine(build_database_url(config))
        try:
            table_names = set(inspect(engine).get_table_names())
            revision = engine.connect().execute(
                text("SELECT version_num FROM alembic_version")
            ).scalar_one()
        finally:
            engine.dispose()

        assert {
            "images",
            "annotations",
            "assets",
            "asset_workspaces",
            "dataset_versions",
            "dataset_version_assets",
            "asset_processing_jobs",
            "alembic_version",
        } <= table_names
        assert revision == "20260619_0002"
    finally:
        config.set("database.db_type", original_db_type)
        config.set("database.sqlite_path", original_sqlite_path)


def test_alembic_configuration_is_checked_into_the_repository():
    requirements = (PROJECT_ROOT / "requirements.txt").read_text(encoding="utf-8")
    env_source = (PROJECT_ROOT / "migrations" / "env.py").read_text(encoding="utf-8")
    revision_source = (
        PROJECT_ROOT
        / "migrations"
        / "versions"
        / "20260619_0001_platform_schema.py"
    ).read_text(encoding="utf-8")
    dataset_version_revision_source = (
        PROJECT_ROOT
        / "migrations"
        / "versions"
        / "20260619_0002_dataset_versions.py"
    ).read_text(encoding="utf-8")

    assert "alembic>=" in requirements
    assert "target_metadata = Base.metadata" in env_source
    assert "build_database_url" in env_source
    assert 'revision = "20260619_0001"' in revision_source
    assert "Base.metadata.create_all" in revision_source
    assert 'revision = "20260619_0002"' in dataset_version_revision_source
    assert 'down_revision = "20260619_0001"' in dataset_version_revision_source


def test_alembic_upgrade_does_not_disable_application_loggers(tmp_path):
    from src.db.migration_runner import upgrade_database

    database_path = tmp_path / "logger-isolation.db"
    config = ConfigManager("config.yaml")
    original_db_type = config.get("database.db_type")
    original_sqlite_path = config.get("database.sqlite_path")
    application_logger = logging.getLogger("src.processor.cleanup_worker")
    application_logger.disabled = False
    config.set("database.db_type", "sqlite")
    config.set("database.sqlite_path", str(database_path))

    try:
        upgrade_database(config)
        assert application_logger.disabled is False
    finally:
        application_logger.disabled = False
        config.set("database.db_type", original_db_type)
        config.set("database.sqlite_path", original_sqlite_path)
