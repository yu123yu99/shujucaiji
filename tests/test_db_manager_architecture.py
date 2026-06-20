import inspect
import os
import shutil
import uuid
from pathlib import Path

from sqlalchemy import create_engine, event, inspect as inspect_engine, text

from src.db.db_manager import DBManager
from src.db.models import Base
from src.db.schema_manager import SchemaMigrationStep, SchemaMigrator


def test_db_manager_uses_explicit_schema_migrator():
    source = Path("src/db/db_manager.py").read_text(encoding="utf-8")

    assert "Base.metadata.create_all" not in source
    assert "ALTER TABLE" not in source
    assert "SchemaMigrator" in source


def test_db_manager_exposes_repository_facade_methods_explicitly():
    source = inspect.getsource(DBManager)

    assert "def __getattr__" not in source
    for method_name in (
        "add_image",
        "add_images_batch",
        "get_all_images",
        "get_image_by_id",
        "save_annotations",
        "get_annotations_for_image",
        "set_system_status",
        "get_system_status",
        "add_video_task",
        "get_video_task_by_id",
        "sync_bk_tree",
    ):
        assert callable(getattr(DBManager, method_name, None)), method_name


def test_schema_migrator_applies_named_steps_idempotently():
    temp_dir = Path(".tmp") / "pytest" / f"db_manager_architecture_{uuid.uuid4().hex}"
    os.makedirs(temp_dir, exist_ok=False)
    db_path = temp_dir / "legacy_schema.db"
    engine = create_engine(f"sqlite:///{db_path}")

    @event.listens_for(engine, "connect")
    def set_sqlite_journal_mode(dbapi_connection, connection_record):
        dbapi_connection.execute("PRAGMA journal_mode=OFF")

    try:
        with engine.begin() as conn:
            conn.execute(text("""
                CREATE TABLE images (
                    id INTEGER PRIMARY KEY,
                    filename VARCHAR(255),
                    local_path VARCHAR(500),
                    status VARCHAR(50),
                    image_hash VARCHAR(64),
                    created_at DATETIME
                )
            """))
            conn.execute(text("""
                CREATE TABLE annotations (
                    id INTEGER PRIMARY KEY,
                    image_id INTEGER,
                    annotation_type VARCHAR(50),
                    label VARCHAR(100),
                    box TEXT,
                    polygon TEXT,
                    is_ai_prelabeled BOOLEAN,
                    updated_at DATETIME
                )
            """))

        migrator = SchemaMigrator(engine, "sqlite")
        step_names = [step.name for step in migrator._migration_steps()]

        assert all(isinstance(step, SchemaMigrationStep) for step in migrator._migration_steps())
        assert len(step_names) == len(set(step_names))

        migrator.upgrade()
        migrator.upgrade()

        inspector = inspect_engine(engine)
        image_columns = {column["name"] for column in inspector.get_columns("images")}
        annotation_columns = {column["name"] for column in inspector.get_columns("annotations")}

        assert {"locked_by", "locked_at", "uncertainty_score", "calibration_params"} <= image_columns
        assert {"version", "confidence"} <= annotation_columns
    finally:
        engine.dispose()
        shutil.rmtree(temp_dir, ignore_errors=True)


def test_schema_migrator_upgrades_legacy_processing_jobs_for_worker_leases():
    temp_dir = Path(".tmp") / "pytest" / f"processing_job_schema_{uuid.uuid4().hex}"
    os.makedirs(temp_dir, exist_ok=False)
    db_path = temp_dir / "legacy_processing_jobs.db"
    engine = create_engine(f"sqlite:///{db_path}")

    try:
        Base.metadata.create_all(engine)
        with engine.begin() as conn:
            conn.execute(text("DROP TABLE asset_processing_jobs"))
            conn.execute(text("""
                CREATE TABLE asset_processing_jobs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    job_id VARCHAR(64) NOT NULL UNIQUE,
                    asset_id VARCHAR(64) NOT NULL,
                    output_asset_id VARCHAR(64),
                    operator_name VARCHAR(128) NOT NULL,
                    operator_version VARCHAR(64),
                    parameters_json TEXT NOT NULL,
                    metrics_json TEXT NOT NULL,
                    error_details_json TEXT NOT NULL,
                    status VARCHAR(32) NOT NULL,
                    source_status VARCHAR(32) NOT NULL,
                    priority INTEGER NOT NULL,
                    worker_id VARCHAR(128),
                    message TEXT,
                    created_at DATETIME NOT NULL,
                    updated_at DATETIME NOT NULL,
                    claimed_at DATETIME,
                    completed_at DATETIME
                )
            """))

        migrator = SchemaMigrator(engine, "sqlite")
        migrator.upgrade()
        migrator.upgrade()

        processing_columns = {
            column["name"]
            for column in inspect_engine(engine).get_columns("asset_processing_jobs")
        }
        assert {
            "attempt_count",
            "max_attempts",
            "heartbeat_at",
            "lease_expires_at",
        } <= processing_columns
    finally:
        engine.dispose()
        shutil.rmtree(temp_dir, ignore_errors=True)


def test_schema_migrator_creates_processing_job_event_audit_table():
    temp_dir = Path(".tmp") / "pytest" / f"processing_job_events_{uuid.uuid4().hex}"
    os.makedirs(temp_dir, exist_ok=False)
    db_path = temp_dir / "processing_job_events.db"
    engine = create_engine(f"sqlite:///{db_path}")

    try:
        migrator = SchemaMigrator(engine, "sqlite")
        migrator.upgrade()
        migrator.upgrade()

        inspector = inspect_engine(engine)
        assert "asset_processing_job_events" in inspector.get_table_names()
        event_columns = {
            column["name"]
            for column in inspector.get_columns("asset_processing_job_events")
        }
        assert {
            "event_id",
            "job_id",
            "event_type",
            "worker_id",
            "message",
            "details_json",
            "created_at",
        } <= event_columns
        event_indexes = {
            index["name"]
            for index in inspector.get_indexes("asset_processing_job_events")
        }
        assert {
            "ix_asset_processing_job_events_job_created_at",
            "ix_asset_processing_job_events_type_created_at",
        } <= event_indexes
    finally:
        engine.dispose()
        shutil.rmtree(temp_dir, ignore_errors=True)


def test_schema_migrator_creates_asset_workspace_tables():
    temp_dir = Path(".tmp") / "pytest" / f"asset_workspaces_{uuid.uuid4().hex}"
    os.makedirs(temp_dir, exist_ok=False)
    db_path = temp_dir / "asset_workspaces.db"
    engine = create_engine(f"sqlite:///{db_path}")

    try:
        migrator = SchemaMigrator(engine, "sqlite")
        migrator.upgrade()
        migrator.upgrade()

        inspector = inspect_engine(engine)
        assert "asset_workspaces" in inspector.get_table_names()
        workspace_columns = {
            column["name"]
            for column in inspector.get_columns("asset_workspaces")
        }
        assert {
            "workspace_id",
            "name",
            "description",
            "status",
            "metadata_json",
            "created_at",
            "updated_at",
        } <= workspace_columns

        assert "asset_workspace_memberships" in inspector.get_table_names()
        membership_columns = {
            column["name"]
            for column in inspector.get_columns("asset_workspace_memberships")
        }
        assert {
            "workspace_id",
            "asset_id",
            "role",
            "created_at",
        } <= membership_columns

        workspace_indexes = {
            index["name"]
            for index in inspector.get_indexes("asset_workspaces")
        }
        membership_indexes = {
            index["name"]
            for index in inspector.get_indexes("asset_workspace_memberships")
        }
        assert "ix_asset_workspaces_status_created_at" in workspace_indexes
        assert {
            "ix_asset_workspace_memberships_workspace_created_at",
            "ix_asset_workspace_memberships_asset_workspace",
        } <= membership_indexes
    finally:
        engine.dispose()
        shutil.rmtree(temp_dir, ignore_errors=True)
