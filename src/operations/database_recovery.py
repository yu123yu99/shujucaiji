from __future__ import annotations

import datetime
import hashlib
import os
import re
import subprocess
import uuid
from pathlib import Path
from typing import Any, Callable, Dict


class DatabaseRecoveryError(ValueError):
    """Raised when a database recovery operation cannot be performed safely."""


class DatabaseRecoveryService:
    """Create and validate PostgreSQL archives without exposing credentials."""

    def __init__(
        self,
        config: Any,
        *,
        runner: Callable[..., subprocess.CompletedProcess] = subprocess.run,
        now_factory: Callable[[], datetime.datetime] = datetime.datetime.utcnow,
    ) -> None:
        self.config = config
        self.runner = runner
        self.now_factory = now_factory

    def create_backup(self) -> Dict[str, Any]:
        self._require_postgresql()
        backup_dir = self._backup_dir()
        backup_dir.mkdir(parents=True, exist_ok=True)
        now = self.now_factory()
        database_name = self._required_text("database.name")
        safe_database_name = re.sub(r"[^A-Za-z0-9_-]+", "-", database_name).strip("-")
        if not safe_database_name:
            raise DatabaseRecoveryError("database.name cannot produce a safe backup filename.")
        filename = (
            f"{safe_database_name}-{now.strftime('%Y%m%dT%H%M%S')}-"
            f"{uuid.uuid4().hex[:8]}.dump"
        )
        archive_path = backup_dir / filename
        partial_path = backup_dir / f"{filename}.partial"
        command = [
            str(self._postgresql_executable("pg_dump_relative_path")),
            "--format=custom",
            "--no-owner",
            "--no-privileges",
            f"--host={self._required_text('database.host')}",
            f"--port={self._required_int('database.port')}",
            f"--username={self._required_text('database.user')}",
            f"--dbname={database_name}",
            f"--file={partial_path}",
        ]
        try:
            self._run(command, include_password=True)
            if not partial_path.is_file() or partial_path.stat().st_size <= 0:
                raise DatabaseRecoveryError("pg_dump did not create a non-empty archive.")
            os.replace(partial_path, archive_path)
            digest = self._sha256(archive_path)
            self._write_checksum(archive_path, digest)
            self._apply_retention()
            verification = self.verify_backup(filename)
            return {
                **verification,
                "created_at": now.isoformat(timespec="seconds"),
            }
        except Exception:
            partial_path.unlink(missing_ok=True)
            raise

    def list_backups(self) -> Dict[str, Any]:
        backup_dir = self._backup_dir()
        if not backup_dir.exists():
            return {"count": 0, "items": []}
        items = [
            self._archive_metadata(path)
            for path in sorted(
                backup_dir.glob("*.dump"),
                key=lambda item: item.stat().st_mtime,
                reverse=True,
            )
            if path.is_file()
        ]
        return {"count": len(items), "items": items}

    def verify_backup(self, filename: str) -> Dict[str, Any]:
        archive_path = self._resolve_archive(filename)
        metadata = self._archive_metadata(archive_path)
        if metadata["checksum_present"] and not metadata["checksum_valid"]:
            return {
                **metadata,
                "status": "invalid",
                "verified": False,
                "archive_readable": False,
                "checksum_initialized": False,
            }
        command = [
            str(self._postgresql_executable("pg_restore_relative_path")),
            "--list",
            str(archive_path),
        ]
        try:
            self._run(command, include_password=False)
        except DatabaseRecoveryError:
            return {
                **metadata,
                "status": "invalid",
                "verified": False,
                "archive_readable": False,
                "checksum_initialized": False,
            }
        checksum_initialized = not metadata["checksum_present"]
        if checksum_initialized:
            self._write_checksum(archive_path, metadata["sha256"])
            metadata = {
                **metadata,
                "checksum_present": True,
                "checksum_valid": True,
            }
        return {
            **metadata,
            "status": "ready",
            "verified": True,
            "archive_readable": True,
            "checksum_initialized": checksum_initialized,
        }

    def build_restore_preflight(self, filename: str) -> Dict[str, Any]:
        verification = self.verify_backup(filename)
        if not verification["verified"]:
            raise DatabaseRecoveryError("Backup verification failed; restore is blocked.")
        archive_path = self._resolve_archive(filename)
        database_name = self._required_text("database.name")
        command = [
            str(self._postgresql_executable("pg_restore_relative_path")),
            "--clean",
            "--if-exists",
            "--no-owner",
            "--no-privileges",
            f"--host={self._required_text('database.host')}",
            f"--port={self._required_int('database.port')}",
            f"--username={self._required_text('database.user')}",
            f"--dbname={database_name}",
            str(archive_path),
        ]
        return {
            "status": "ready",
            "filename": filename,
            "target_database": database_name,
            "requires_platform_shutdown": True,
            "environment_requirements": ["PGPASSWORD"],
            "command": command,
            "verification": verification,
        }

    def _run(self, command: list[str], *, include_password: bool) -> None:
        env = os.environ.copy()
        if include_password:
            env["PGPASSWORD"] = self._required_text("database.password")
        result = self.runner(
            command,
            check=False,
            capture_output=True,
            text=True,
            env=env,
            timeout=self._required_int("database.backup_command_timeout_seconds"),
        )
        if result.returncode != 0:
            raise DatabaseRecoveryError(
                "PostgreSQL recovery command failed; inspect server logs for details."
            )

    def _apply_retention(self) -> None:
        retention_count = self._required_int("database.backup_retention_count")
        if retention_count < 1:
            raise DatabaseRecoveryError("database.backup_retention_count must be positive.")
        archives = sorted(
            self._backup_dir().glob("*.dump"),
            key=lambda item: item.stat().st_mtime,
            reverse=True,
        )
        for archive in archives[retention_count:]:
            archive.unlink(missing_ok=True)
            self._checksum_path(archive).unlink(missing_ok=True)

    def _archive_metadata(self, archive_path: Path) -> Dict[str, Any]:
        digest = self._sha256(archive_path)
        checksum_path = self._checksum_path(archive_path)
        expected_digest = checksum_path.read_text(encoding="ascii").strip() if checksum_path.is_file() else ""
        modified_at = datetime.datetime.fromtimestamp(archive_path.stat().st_mtime)
        return {
            "filename": archive_path.name,
            "size_bytes": archive_path.stat().st_size,
            "sha256": digest,
            "checksum_present": bool(expected_digest),
            "checksum_valid": bool(expected_digest) and expected_digest == digest,
            "created_at": modified_at.isoformat(timespec="seconds"),
        }

    def _resolve_archive(self, filename: str) -> Path:
        if not isinstance(filename, str) or not filename or filename != Path(filename).name:
            raise DatabaseRecoveryError("Backup filename is invalid.")
        if not filename.endswith(".dump"):
            raise DatabaseRecoveryError("Backup filename must use the .dump suffix.")
        backup_dir = self._backup_dir()
        archive_path = (backup_dir / filename).resolve()
        if archive_path.parent != backup_dir:
            raise DatabaseRecoveryError("Backup filename escapes the configured directory.")
        if not archive_path.is_file():
            raise DatabaseRecoveryError("Backup archive was not found.")
        return archive_path

    def _backup_dir(self) -> Path:
        return Path(self._required_text("database.backup_dir")).resolve()

    def _postgresql_executable(self, relative_key: str) -> Path:
        install_dir = Path(
            self._required_text("runtime_environment.postgresql.install_dir")
        ).resolve()
        relative_path = Path(
            self._required_text(f"runtime_environment.postgresql.{relative_key}")
        )
        if relative_path.is_absolute() or ".." in relative_path.parts:
            raise DatabaseRecoveryError(
                f"runtime_environment.postgresql.{relative_key} must be a safe relative path."
            )
        executable = install_dir / relative_path
        if not executable.is_file():
            raise DatabaseRecoveryError(f"PostgreSQL executable is missing: {relative_key}.")
        return executable

    def _require_postgresql(self) -> None:
        if self._required_text("database.db_type").lower() != "postgresql":
            raise DatabaseRecoveryError("Database backup requires PostgreSQL.")

    def _required_text(self, key: str) -> str:
        value = self.config.get(key)
        if value is None or not str(value).strip():
            raise DatabaseRecoveryError(f"Missing required configuration: {key}.")
        return str(value).strip()

    def _required_int(self, key: str) -> int:
        value = self.config.get(key)
        try:
            return int(value)
        except (TypeError, ValueError) as exc:
            raise DatabaseRecoveryError(
                f"Configuration value must be an integer: {key}."
            ) from exc

    @staticmethod
    def _sha256(path: Path) -> str:
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()

    @staticmethod
    def _checksum_path(archive_path: Path) -> Path:
        return archive_path.with_name(f"{archive_path.name}.sha256")

    def _write_checksum(self, archive_path: Path, digest: str) -> None:
        checksum_path = self._checksum_path(archive_path)
        partial_path = checksum_path.with_name(f"{checksum_path.name}.partial")
        partial_path.write_text(digest, encoding="ascii")
        os.replace(partial_path, checksum_path)
