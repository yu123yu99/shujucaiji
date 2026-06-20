import json
import sys
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api.routes.config import router as config_router
from src.config.runtime_preflight import RuntimeEnvironmentPreflightService


class RuntimePreflightConfig:
    def __init__(self, tmp_path: Path):
        postgresql_root = tmp_path / "PostgreSQL"
        psql_path = postgresql_root / "bin" / "psql.exe"
        psql_path.parent.mkdir(parents=True)
        psql_path.write_bytes(b"")
        (psql_path.parent / "pg_dump.exe").write_bytes(b"")
        (psql_path.parent / "pg_restore.exe").write_bytes(b"")
        self.values = {
            "runtime_environment.python.executable_path": sys.executable,
            "runtime_environment.postgresql.install_dir": str(postgresql_root),
            "runtime_environment.postgresql.psql_relative_path": "bin/psql.exe",
            "runtime_environment.postgresql.pg_dump_relative_path": "bin/pg_dump.exe",
            "runtime_environment.postgresql.pg_restore_relative_path": "bin/pg_restore.exe",
            "runtime_environment.database.expected_type": "postgresql",
            "database.db_type": "postgresql",
            "database.host": "127.0.0.1",
            "database.port": 5432,
            "database.user": "postgres",
            "database.password": "super-secret-password",
            "database.name": "shujucaiji",
        }

    def get(self, key, default=None):
        return self.values.get(key, default)


class PartialRuntimePreflightConfig:
    def get(self, key, default=None):
        values = {
            "database.db_type": "sqlite",
        }
        return values.get(key, default)


def test_runtime_environment_preflight_checks_paths_without_leaking_secrets(tmp_path):
    config = RuntimePreflightConfig(tmp_path)

    report = RuntimeEnvironmentPreflightService(config).evaluate()

    assert report["status"] == "ready"
    assert report["python"]["configured_path"].endswith("python.exe")
    assert report["python"]["configured_exists"] is True
    assert report["postgresql"]["install_dir_exists"] is True
    assert report["postgresql"]["psql_exists"] is True
    assert report["postgresql"]["pg_dump_exists"] is True
    assert report["postgresql"]["pg_restore_exists"] is True
    assert report["database"]["expected_type"] == "postgresql"
    assert report["database"]["configured_type"] == "postgresql"
    assert report["database"]["password_configured"] is True
    assert report["database"]["connection_secret_exposed"] is False
    assert "super-secret-password" not in json.dumps(report, ensure_ascii=False)


def test_runtime_environment_preflight_safe_evaluation_handles_partial_config():
    report = RuntimeEnvironmentPreflightService(
        PartialRuntimePreflightConfig()
    ).evaluate_safe()

    assert report["status"] == "warning"
    assert report["python"] == {}
    assert report["postgresql"] == {}
    assert report["database"]["configured_type"] == "sqlite"
    assert report["database"]["connection_secret_exposed"] is False
    assert report["blockers"] == []
    assert report["warnings"] == [
        "Runtime environment preflight configuration is incomplete."
    ]


def test_system_status_exposes_runtime_environment_preflight(tmp_path, monkeypatch):
    app = FastAPI()
    app.state.config = RuntimePreflightConfig(tmp_path)
    app.include_router(config_router, prefix="/api")
    monkeypatch.setattr(
        "src.config.redis_client.is_physical_redis_connected",
        lambda: False,
    )
    client = TestClient(app)

    response = client.get("/api/config/system-status")

    assert response.status_code == 200
    payload = response.json()
    assert payload["runtime_environment"]["status"] == "ready"
    assert payload["runtime_environment"]["database"]["password_configured"] is True
    assert "super-secret-password" not in response.text
