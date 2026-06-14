import inspect
import os
import shutil
import uuid
from pathlib import Path

from sqlalchemy import create_engine, event, inspect as inspect_engine, text

from src.db.db_manager import DBManager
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
