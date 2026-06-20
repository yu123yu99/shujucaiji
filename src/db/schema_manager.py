import logging
from dataclasses import dataclass
from typing import Callable

from src.db.models import Base


logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class SchemaMigrationStep:
    name: str
    table_name: str
    column_name: str
    sql_factory: Callable[[str], str]

    def build_sql(self, db_type: str) -> str:
        return self.sql_factory(db_type)


class SchemaMigrator:
    """
    Owns all database schema creation and compatibility migrations.

    DBManager intentionally delegates schema changes here so application startup
    has one explicit place to audit before it creates tables or adds columns.
    """

    def __init__(self, engine, db_type: str):
        self.engine = engine
        self.db_type = db_type

    def upgrade(self) -> None:
        Base.metadata.create_all(self.engine)
        self._apply_registered_migrations()
        ensure_declared_indexes(self.engine)

    def _apply_registered_migrations(self) -> None:
        from sqlalchemy import inspect, text

        inspector = inspect(self.engine)
        table_columns = {
            table_name: {column["name"] for column in inspector.get_columns(table_name)}
            for table_name in inspector.get_table_names()
        }

        applied_steps: list[str] = []
        try:
            with self.engine.begin() as conn:
                for step in self._migration_steps():
                    existing_columns = table_columns.get(step.table_name)
                    if existing_columns is None:
                        raise RuntimeError(
                            f"Schema migration '{step.name}' targets missing table '{step.table_name}'."
                        )
                    if step.column_name in existing_columns:
                        logger.debug("DB migration skipped %s; column already exists.", step.name)
                        continue
                    conn.execute(text(step.build_sql(self.db_type)))
                    existing_columns.add(step.column_name)
                    applied_steps.append(step.name)
                    logger.info(
                        "DB migration applied %s: added column %s to %s table.",
                        step.name,
                        step.column_name,
                        step.table_name,
                    )
        except Exception as migration_err:
            logger.exception("Auto DB migration failed after applying steps %s.", applied_steps)
            raise RuntimeError("Auto DB schema migration failed; startup aborted.") from migration_err

    def _migration_steps(self) -> list[SchemaMigrationStep]:
        return [
            SchemaMigrationStep(
                name="images_locked_by",
                table_name="images",
                column_name="locked_by",
                sql_factory=lambda _: "ALTER TABLE images ADD COLUMN locked_by VARCHAR(100) NULL",
            ),
            SchemaMigrationStep(
                name="images_locked_at",
                table_name="images",
                column_name="locked_at",
                sql_factory=lambda db_type: (
                    "ALTER TABLE images ADD COLUMN locked_at "
                    f"{'TIMESTAMP' if db_type == 'postgresql' else 'DATETIME'} NULL"
                ),
            ),
            SchemaMigrationStep(
                name="images_uncertainty_score",
                table_name="images",
                column_name="uncertainty_score",
                sql_factory=lambda _: (
                    "ALTER TABLE images ADD COLUMN uncertainty_score FLOAT DEFAULT 0.0 NULL"
                ),
            ),
            SchemaMigrationStep(
                name="images_calibration_params",
                table_name="images",
                column_name="calibration_params",
                sql_factory=lambda _: "ALTER TABLE images ADD COLUMN calibration_params TEXT NULL",
            ),
            SchemaMigrationStep(
                name="annotations_version",
                table_name="annotations",
                column_name="version",
                sql_factory=lambda _: "ALTER TABLE annotations ADD COLUMN version INTEGER DEFAULT 1 NOT NULL",
            ),
            SchemaMigrationStep(
                name="annotations_confidence",
                table_name="annotations",
                column_name="confidence",
                sql_factory=lambda _: "ALTER TABLE annotations ADD COLUMN confidence FLOAT DEFAULT 1.0 NULL",
            ),
            SchemaMigrationStep(
                name="annotations_text_payload",
                table_name="annotations",
                column_name="text_payload",
                sql_factory=lambda _: "ALTER TABLE annotations ADD COLUMN text_payload TEXT NULL",
            ),
            SchemaMigrationStep(
                name="crawler_jobs_attempt_count",
                table_name="crawler_jobs",
                column_name="attempt_count",
                sql_factory=lambda _: "ALTER TABLE crawler_jobs ADD COLUMN attempt_count INTEGER DEFAULT 0 NOT NULL",
            ),
            SchemaMigrationStep(
                name="crawler_jobs_max_attempts",
                table_name="crawler_jobs",
                column_name="max_attempts",
                sql_factory=lambda _: "ALTER TABLE crawler_jobs ADD COLUMN max_attempts INTEGER DEFAULT 1 NOT NULL",
            ),
            SchemaMigrationStep(
                name="crawler_jobs_next_attempt_at",
                table_name="crawler_jobs",
                column_name="next_attempt_at",
                sql_factory=lambda db_type: (
                    "ALTER TABLE crawler_jobs ADD COLUMN next_attempt_at "
                    f"{'TIMESTAMP' if db_type == 'postgresql' else 'DATETIME'} NULL"
                ),
            ),
            SchemaMigrationStep(
                name="asset_processing_jobs_attempt_count",
                table_name="asset_processing_jobs",
                column_name="attempt_count",
                sql_factory=lambda _: (
                    "ALTER TABLE asset_processing_jobs ADD COLUMN "
                    "attempt_count INTEGER DEFAULT 0 NOT NULL"
                ),
            ),
            SchemaMigrationStep(
                name="asset_processing_jobs_max_attempts",
                table_name="asset_processing_jobs",
                column_name="max_attempts",
                sql_factory=lambda _: (
                    "ALTER TABLE asset_processing_jobs ADD COLUMN "
                    "max_attempts INTEGER DEFAULT 1 NOT NULL"
                ),
            ),
            SchemaMigrationStep(
                name="asset_processing_jobs_heartbeat_at",
                table_name="asset_processing_jobs",
                column_name="heartbeat_at",
                sql_factory=lambda db_type: (
                    "ALTER TABLE asset_processing_jobs ADD COLUMN heartbeat_at "
                    f"{'TIMESTAMP' if db_type == 'postgresql' else 'DATETIME'} NULL"
                ),
            ),
            SchemaMigrationStep(
                name="asset_processing_jobs_lease_expires_at",
                table_name="asset_processing_jobs",
                column_name="lease_expires_at",
                sql_factory=lambda db_type: (
                    "ALTER TABLE asset_processing_jobs ADD COLUMN lease_expires_at "
                    f"{'TIMESTAMP' if db_type == 'postgresql' else 'DATETIME'} NULL"
                ),
            ),
        ]


def ensure_declared_indexes(engine) -> None:
    for table in Base.metadata.sorted_tables:
        for index in table.indexes:
            index.create(bind=engine, checkfirst=True)
            logger.debug("Database index verified: %s", index.name)
