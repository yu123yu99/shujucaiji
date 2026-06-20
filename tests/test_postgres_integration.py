import os

import pytest
from sqlalchemy import inspect, text

from src.config.config_manager import ConfigManager
from src.db.db_manager import DBManager
from src.db.models import AssetModel, ImageModel


def test_postgres_schema_initializes_and_accepts_round_trip(monkeypatch):
    if not os.getenv("DATABASE_PASSWORD"):
        pytest.skip("PostgreSQL integration credentials are not configured.")

    monkeypatch.setenv("DATABASE_DB_TYPE", "postgresql")
    config = ConfigManager("config.yaml")
    db = DBManager(config)

    try:
        with db.engine.begin() as connection:
            database_name, database_user = connection.execute(
                text("SELECT current_database(), current_user")
            ).one()

        table_names = set(inspect(db.engine).get_table_names())
        assert database_name == config.get("database.name")
        assert database_user == config.get("database.user")
        assert {
            "images",
            "annotations",
            "assets",
            "asset_workspaces",
            "dataset_versions",
            "dataset_version_assets",
        } <= table_names

        local_path = os.path.abspath("data/raw/ci-postgres-smoke.jpg")
        with db.session_scope() as session:
            session.query(ImageModel).filter(ImageModel.local_path == local_path).delete()
            session.query(AssetModel).filter(AssetModel.uri == local_path).delete()

        image_id = db.add_image("ci-postgres-smoke.jpg", local_path)
        stored = db.get_image_by_id(image_id)
        assert stored["filename"] == "ci-postgres-smoke.jpg"

        with db.session_scope() as session:
            session.query(ImageModel).filter(ImageModel.id == image_id).delete()
            session.query(AssetModel).filter(
                AssetModel.asset_id == f"image:{image_id}"
            ).delete()
    finally:
        db.Session.remove()
        db.engine.dispose()
