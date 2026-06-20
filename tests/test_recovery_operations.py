import json
import subprocess
from datetime import datetime
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api.routes.recovery import router as recovery_router
from src.operations.database_recovery import (
    DatabaseRecoveryError,
    DatabaseRecoveryService,
)


class RecoveryConfig:
    def __init__(self, root: Path):
        install_dir = root / "PostgreSQL"
        bin_dir = install_dir / "bin"
        bin_dir.mkdir(parents=True)
        (bin_dir / "pg_dump.exe").write_bytes(b"")
        (bin_dir / "pg_restore.exe").write_bytes(b"")
        self.values = {
            "runtime_environment.postgresql.install_dir": str(install_dir),
            "runtime_environment.postgresql.pg_dump_relative_path": "bin/pg_dump.exe",
            "runtime_environment.postgresql.pg_restore_relative_path": "bin/pg_restore.exe",
            "database.backup_dir": str(root / "backups"),
            "database.backup_retention_count": 2,
            "database.backup_command_timeout_seconds": 120,
            "database.db_type": "postgresql",
            "database.host": "127.0.0.1",
            "database.port": 5432,
            "database.user": "postgres",
            "database.password": "recovery-secret",
            "database.name": "shujucaiji",
        }

    def get(self, key, default=None):
        return self.values.get(key, default)


class RecoveryRunner:
    def __init__(self):
        self.calls = []

    def __call__(self, command, **kwargs):
        self.calls.append((command, kwargs))
        executable = Path(command[0]).name
        if executable == "pg_dump.exe":
            output_arg = next(item for item in command if item.startswith("--file="))
            Path(output_arg.split("=", 1)[1]).write_bytes(b"PGDMP-test-backup")
        return subprocess.CompletedProcess(command, 0, stdout="archive ok", stderr="")


def build_service(tmp_path: Path):
    runner = RecoveryRunner()
    service = DatabaseRecoveryService(
        RecoveryConfig(tmp_path),
        runner=runner,
        now_factory=lambda: datetime(2026, 6, 20, 12, 30, 45),
    )
    return service, runner


def test_create_backup_is_atomic_verified_and_never_exposes_password(tmp_path):
    service, runner = build_service(tmp_path)

    result = service.create_backup()

    assert result["status"] == "ready"
    assert result["filename"].startswith("shujucaiji-20260620T123045-")
    assert result["filename"].endswith(".dump")
    assert result["size_bytes"] == len(b"PGDMP-test-backup")
    assert len(result["sha256"]) == 64
    assert result["verified"] is True
    assert (tmp_path / "backups" / result["filename"]).read_bytes() == b"PGDMP-test-backup"
    assert not list((tmp_path / "backups").glob("*.partial"))

    serialized_commands = json.dumps([call[0] for call in runner.calls], default=str)
    serialized_result = json.dumps(result)
    assert "recovery-secret" not in serialized_commands
    assert "recovery-secret" not in serialized_result
    assert runner.calls[0][1]["env"]["PGPASSWORD"] == "recovery-secret"
    assert Path(runner.calls[0][0][0]).name == "pg_dump.exe"
    assert Path(runner.calls[1][0][0]).name == "pg_restore.exe"


def test_verify_backup_rejects_path_traversal_and_detects_checksum_tampering(tmp_path):
    service, _runner = build_service(tmp_path)
    created = service.create_backup()

    with pytest.raises(DatabaseRecoveryError, match="filename"):
        service.verify_backup("../outside.dump")

    backup_path = tmp_path / "backups" / created["filename"]
    backup_path.write_bytes(b"tampered")
    verification = service.verify_backup(created["filename"])

    assert verification["status"] == "invalid"
    assert verification["verified"] is False
    assert verification["checksum_valid"] is False


def test_restore_preflight_returns_offline_command_without_secrets(tmp_path):
    service, _runner = build_service(tmp_path)
    created = service.create_backup()

    result = service.build_restore_preflight(created["filename"])

    assert result["status"] == "ready"
    assert result["requires_platform_shutdown"] is True
    assert result["target_database"] == "shujucaiji"
    assert result["environment_requirements"] == ["PGPASSWORD"]
    assert "--clean" in result["command"]
    assert "--if-exists" in result["command"]
    assert "recovery-secret" not in json.dumps(result)


def test_verify_legacy_backup_initializes_checksum_after_archive_check(tmp_path):
    service, runner = build_service(tmp_path)
    backup_dir = tmp_path / "backups"
    backup_dir.mkdir(parents=True)
    archive = backup_dir / "legacy.dump"
    archive.write_bytes(b"PGDMP-legacy-backup")

    result = service.verify_backup(archive.name)

    assert result["status"] == "ready"
    assert result["verified"] is True
    assert result["checksum_valid"] is True
    assert result["checksum_initialized"] is True
    assert (backup_dir / "legacy.dump.sha256").read_text(encoding="ascii") == result["sha256"]
    assert Path(runner.calls[-1][0][0]).name == "pg_restore.exe"


def test_backup_retention_keeps_only_configured_number_of_archives(tmp_path):
    service, _runner = build_service(tmp_path)
    backup_dir = tmp_path / "backups"
    backup_dir.mkdir(parents=True)
    for index in range(3):
        archive = backup_dir / f"old-{index}.dump"
        archive.write_bytes(f"archive-{index}".encode())
        archive.touch()

    service.create_backup()

    assert len(list(backup_dir.glob("*.dump"))) == 2


def test_recovery_routes_delegate_to_service_without_returning_secrets(
    tmp_path,
    monkeypatch,
):
    config = RecoveryConfig(tmp_path)
    app = FastAPI()
    app.state.config = config
    app.include_router(recovery_router, prefix="/api")
    client = TestClient(app)
    archive = {
        "status": "ready",
        "filename": "safe.dump",
        "verified": True,
    }
    monkeypatch.setattr(DatabaseRecoveryService, "list_backups", lambda self: {"count": 1, "items": [archive]})
    monkeypatch.setattr(DatabaseRecoveryService, "create_backup", lambda self: archive)
    monkeypatch.setattr(DatabaseRecoveryService, "verify_backup", lambda self, filename: {**archive, "filename": filename})
    monkeypatch.setattr(
        DatabaseRecoveryService,
        "build_restore_preflight",
        lambda self, filename: {
            "status": "ready",
            "filename": filename,
            "requires_platform_shutdown": True,
            "command": ["pg_restore", filename],
        },
    )

    assert client.get("/api/recovery/database/backups").json()["count"] == 1
    assert client.post("/api/recovery/database/backups").json() == archive
    assert client.post("/api/recovery/database/backups/safe.dump/verify").json()["verified"] is True
    preflight = client.post("/api/recovery/database/backups/safe.dump/restore-preflight").json()
    assert preflight["requires_platform_shutdown"] is True
    assert "recovery-secret" not in json.dumps(preflight)


def test_recovery_routes_return_validation_error_for_unsafe_archive(tmp_path):
    app = FastAPI()
    app.state.config = RecoveryConfig(tmp_path)
    app.include_router(recovery_router, prefix="/api")
    client = TestClient(app)

    response = client.post(
        "/api/recovery/database/backups/missing.dump/restore-preflight"
    )

    assert response.status_code == 400
    assert "not found" in response.json()["detail"].lower()
