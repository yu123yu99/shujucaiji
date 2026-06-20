from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any, Dict


class RuntimeEnvironmentPreflightService:
    """Build a safe runtime readiness report without exposing secrets."""

    INCOMPLETE_CONFIGURATION_WARNING = (
        "Runtime environment preflight configuration is incomplete."
    )

    def __init__(self, config: Any):
        self.config = config

    def evaluate(self) -> Dict[str, Any]:
        python = self._python_report()
        postgresql = self._postgresql_report()
        database = self._database_report()
        blockers = [
            *python["blockers"],
            *postgresql["blockers"],
            *database["blockers"],
        ]
        warnings = [
            *python["warnings"],
            *postgresql["warnings"],
            *database["warnings"],
        ]
        return {
            "status": self._status(blockers, warnings),
            "python": self._without_messages(python),
            "postgresql": self._without_messages(postgresql),
            "database": self._without_messages(database),
            "blockers": blockers,
            "warnings": warnings,
        }

    def evaluate_safe(self) -> Dict[str, Any]:
        """Evaluate optional health telemetry without breaking the status API."""
        try:
            return self.evaluate()
        except (OSError, ValueError):
            configured_type = str(
                self.config.get("database.db_type") or ""
            ).strip().lower()
            expected_type = str(
                self.config.get("runtime_environment.database.expected_type")
                or configured_type
            ).strip().lower()
            return {
                "status": "warning",
                "python": {},
                "postgresql": {},
                "database": {
                    "expected_type": expected_type,
                    "configured_type": configured_type,
                    "host_configured": self._text_configured("database.host"),
                    "port_configured": self.config.get("database.port") is not None,
                    "user_configured": self._text_configured("database.user"),
                    "password_configured": self._secret_configured(
                        "database.password"
                    ),
                    "name_configured": self._text_configured("database.name"),
                    "connection_secret_exposed": False,
                },
                "blockers": [],
                "warnings": [self.INCOMPLETE_CONFIGURATION_WARNING],
            }

    def _python_report(self) -> Dict[str, Any]:
        configured_path = self._required_text(
            "runtime_environment.python.executable_path"
        )
        configured_exists = self._path_exists(configured_path)
        current_path = sys.executable
        matches_current = self._same_path(configured_path, current_path)
        blockers = [] if configured_exists else ["Configured Python executable was not found."]
        warnings = [] if matches_current else ["Current Python executable differs from configured runtime."]
        return {
            "configured_path": configured_path,
            "configured_exists": configured_exists,
            "current_path": current_path,
            "matches_current": matches_current,
            "blockers": blockers,
            "warnings": warnings,
        }

    def _postgresql_report(self) -> Dict[str, Any]:
        install_dir = self._required_text(
            "runtime_environment.postgresql.install_dir"
        )
        executable_paths = {
            name: str(
                Path(install_dir)
                / self._safe_relative_path(
                    self._required_text(
                        f"runtime_environment.postgresql.{name}_relative_path"
                    )
                )
            )
            for name in ("psql", "pg_dump", "pg_restore")
        }
        install_dir_exists = self._path_exists(install_dir)
        executable_exists = {
            name: self._path_exists(path)
            for name, path in executable_paths.items()
        }
        blockers = []
        if not install_dir_exists:
            blockers.append("Configured PostgreSQL install directory was not found.")
        if not executable_exists["psql"]:
            blockers.append("Configured PostgreSQL client executable was not found.")
        if not executable_exists["pg_dump"]:
            blockers.append("Configured PostgreSQL backup executable was not found.")
        if not executable_exists["pg_restore"]:
            blockers.append("Configured PostgreSQL restore executable was not found.")
        return {
            "install_dir": install_dir,
            "install_dir_exists": install_dir_exists,
            **{
                f"{name}_path": path
                for name, path in executable_paths.items()
            },
            **{
                f"{name}_exists": exists
                for name, exists in executable_exists.items()
            },
            "blockers": blockers,
            "warnings": [],
        }

    def _database_report(self) -> Dict[str, Any]:
        expected_type = self._required_text(
            "runtime_environment.database.expected_type"
        ).lower()
        configured_type = str(self.config.get("database.db_type") or "").strip().lower()
        password_configured = self._secret_configured("database.password")
        host_configured = self._text_configured("database.host")
        name_configured = self._text_configured("database.name")
        user_configured = self._text_configured("database.user")
        port_configured = self.config.get("database.port") is not None
        blockers = []
        warnings = []
        if configured_type != expected_type:
            blockers.append("Configured database type does not match the expected platform database.")
        if expected_type == "postgresql":
            missing = [
                name
                for name, configured in {
                    "host": host_configured,
                    "port": port_configured,
                    "user": user_configured,
                    "password": password_configured,
                    "name": name_configured,
                }.items()
                if not configured
            ]
            if missing:
                warnings.append(
                    "PostgreSQL connection settings are incomplete: "
                    + ", ".join(missing)
                )
        return {
            "expected_type": expected_type,
            "configured_type": configured_type,
            "host_configured": host_configured,
            "port_configured": port_configured,
            "user_configured": user_configured,
            "password_configured": password_configured,
            "name_configured": name_configured,
            "connection_secret_exposed": False,
            "blockers": blockers,
            "warnings": warnings,
        }

    def _required_text(self, key: str) -> str:
        value = str(self.config.get(key) or "").strip()
        if not value:
            raise ValueError(f"Missing required configuration: {key}")
        return value

    def _safe_relative_path(self, value: str) -> Path:
        path = Path(value)
        if path.is_absolute() or ".." in path.parts:
            raise ValueError(
                "PostgreSQL executable paths must be safe relative paths."
            )
        return path

    @staticmethod
    def _path_exists(value: str) -> bool:
        return Path(value).exists()

    @staticmethod
    def _same_path(left: str, right: str) -> bool:
        try:
            return os.path.samefile(left, right)
        except OSError:
            return os.path.abspath(left).lower() == os.path.abspath(right).lower()

    def _text_configured(self, key: str) -> bool:
        return bool(str(self.config.get(key) or "").strip())

    def _secret_configured(self, key: str) -> bool:
        value = str(self.config.get(key) or "").strip()
        return bool(value and not value.startswith("YOUR_"))

    @staticmethod
    def _status(blockers: list[str], warnings: list[str]) -> str:
        if blockers:
            return "blocked"
        if warnings:
            return "warning"
        return "ready"

    @staticmethod
    def _without_messages(section: Dict[str, Any]) -> Dict[str, Any]:
        return {
            key: value
            for key, value in section.items()
            if key not in {"blockers", "warnings"}
        }
