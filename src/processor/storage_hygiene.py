from __future__ import annotations

import datetime as _dt
import os
import time
from pathlib import Path
from typing import Any, Iterable

from src.config.config_manager import ConfigManager


def build_storage_hygiene_preview(config: ConfigManager, *, now: float | None = None) -> dict[str, Any]:
    """Build a read-only preview of cleanup candidates from the configured storage policy."""
    return StorageHygienePreviewService(config).build(now=now)


class StorageHygienePreviewService:
    """Read-only storage cleanup preview aligned with the configured cleanup policy."""

    def __init__(self, config: ConfigManager):
        self._config = config

    def build(self, *, now: float | None = None) -> dict[str, Any]:
        current_time = time.time() if now is None else now
        sample_limit = self._required_int("storage.cleanup.preview_sample_limit")

        categories = [
            self._expired_exports(current_time, sample_limit),
            self._expired_processed_previews(current_time, sample_limit),
            self._expired_video_status_files(current_time, sample_limit),
            self._expired_temp_upload_sessions(current_time, sample_limit),
            self._expired_reports(current_time, sample_limit),
        ]
        total_candidates = sum(category["count"] for category in categories)
        total_bytes = sum(category["bytes"] for category in categories)

        return {
            "read_only": True,
            "generated_at": self._format_timestamp(current_time),
            "total_candidates": total_candidates,
            "total_bytes": total_bytes,
            "categories": categories,
        }

    def _expired_exports(self, now: float, sample_limit: int) -> dict[str, Any]:
        export_dir = self._optional_path("storage.export_dir")
        max_age = self._required_int("storage.cleanup.file_max_age_seconds")
        extensions = self._configured_suffixes("storage.cleanup.preview_rules.export_package_extensions")
        candidates = []
        for path in self._iter_children(export_dir):
            if path.is_file() and self._matches_suffix(path.name, extensions) and self._is_older_than(path, now, max_age):
                candidates.append(self._candidate(path, now, "expired_export"))
        return self._category(
            key="expired_exports",
            title="Expired export packages",
            policy={
                "directory": str(export_dir) if export_dir else None,
                "max_age_seconds": max_age,
                "extensions": sorted(extensions),
            },
            candidates=candidates,
            sample_limit=sample_limit,
        )

    def _expired_processed_previews(self, now: float, sample_limit: int) -> dict[str, Any]:
        processed_dir = self._optional_path("storage.processed_data_dir")
        max_age = self._required_int("storage.cleanup.preview_max_age_seconds")
        prefixes = self._configured_prefixes("storage.cleanup.preview_rules.processed_preview_prefixes")
        candidates = []
        for path in self._iter_children(processed_dir):
            if path.is_file() and self._matches_prefix(path.name, prefixes) and self._is_older_than(path, now, max_age):
                candidates.append(self._candidate(path, now, "expired_preview"))
        return self._category(
            key="expired_processed_previews",
            title="Expired processed previews",
            policy={
                "directory": str(processed_dir) if processed_dir else None,
                "max_age_seconds": max_age,
                "prefixes": sorted(prefixes),
            },
            candidates=candidates,
            sample_limit=sample_limit,
        )

    def _expired_video_status_files(self, now: float, sample_limit: int) -> dict[str, Any]:
        runs_dir = self._optional_path("storage.runs_dir")
        max_age = self._required_int("storage.cleanup.file_max_age_seconds")
        prefixes = self._configured_prefixes("storage.cleanup.preview_rules.video_status_prefixes")
        extensions = self._configured_suffixes("storage.cleanup.preview_rules.video_status_extensions")
        candidates = []
        for path in self._iter_children(runs_dir):
            if (
                path.is_file()
                and self._matches_prefix(path.name, prefixes)
                and self._matches_suffix(path.name, extensions)
                and self._is_older_than(path, now, max_age)
            ):
                candidates.append(self._candidate(path, now, "expired_video_status"))
        return self._category(
            key="expired_video_status_files",
            title="Expired video status files",
            policy={
                "directory": str(runs_dir) if runs_dir else None,
                "max_age_seconds": max_age,
                "prefixes": sorted(prefixes),
                "extensions": sorted(extensions),
            },
            candidates=candidates,
            sample_limit=sample_limit,
        )

    def _expired_temp_upload_sessions(self, now: float, sample_limit: int) -> dict[str, Any]:
        temp_upload_dir = self._optional_path("storage.temp_upload_dir")
        max_age = self._required_int("storage.cleanup.temp_upload_max_age_seconds")
        candidates = []
        for path in self._iter_children(temp_upload_dir):
            latest_mtime = self._latest_tree_mtime(path) if path.is_dir() else None
            if latest_mtime is not None and now - latest_mtime > max_age:
                candidates.append(self._candidate(path, now, "expired_upload_session", modified_at=latest_mtime))
        return self._category(
            key="expired_temp_upload_sessions",
            title="Expired temp upload sessions",
            policy={
                "directory": str(temp_upload_dir) if temp_upload_dir else None,
                "max_age_seconds": max_age,
            },
            candidates=candidates,
            sample_limit=sample_limit,
        )

    def _expired_reports(self, now: float, sample_limit: int) -> dict[str, Any]:
        reports_dir = self._optional_path("storage.reports_dir")
        reports_to_keep = self._required_int("storage.cleanup.reports_to_keep")
        extensions = self._configured_suffixes("storage.cleanup.report_extensions")
        report_files = [
            path
            for path in self._iter_children(reports_dir)
            if path.is_file() and self._matches_suffix(path.name, extensions)
        ]
        report_files.sort(key=lambda path: self._safe_mtime(path), reverse=True)
        candidates = [
            self._candidate(path, now, "expired_report")
            for path in report_files[reports_to_keep:]
        ]
        return self._category(
            key="expired_reports",
            title="Expired retained reports",
            policy={
                "directory": str(reports_dir) if reports_dir else None,
                "reports_to_keep": reports_to_keep,
                "extensions": sorted(extensions),
            },
            candidates=candidates,
            sample_limit=sample_limit,
        )

    def _category(
        self,
        *,
        key: str,
        title: str,
        policy: dict[str, Any],
        candidates: list[dict[str, Any]],
        sample_limit: int,
    ) -> dict[str, Any]:
        candidates.sort(key=lambda item: item["modified_at"] or "", reverse=False)
        return {
            "key": key,
            "title": title,
            "count": len(candidates),
            "bytes": sum(item["size_bytes"] for item in candidates),
            "policy": policy,
            "truncated": len(candidates) > sample_limit,
            "samples": candidates[:sample_limit],
        }

    def _candidate(
        self,
        path: Path,
        now: float,
        reason: str,
        *,
        modified_at: float | None = None,
    ) -> dict[str, Any]:
        mtime = self._safe_mtime(path) if modified_at is None else modified_at
        return {
            "name": path.name,
            "path": str(path),
            "kind": "directory" if path.is_dir() else "file",
            "reason": reason,
            "size_bytes": self._path_size(path),
            "modified_at": self._format_timestamp(mtime) if mtime else None,
            "age_seconds": max(0, int(now - mtime)) if mtime else None,
        }

    def _optional_path(self, key: str) -> Path | None:
        value = self._config.get(key)
        if not value:
            return None
        return Path(os.fspath(value)).resolve()

    def _required_int(self, key: str) -> int:
        value = self._config.get(key)
        if value is None:
            raise ValueError(f"Missing required configuration: {key}")
        return int(value)

    def _configured_prefixes(self, key: str) -> tuple[str, ...]:
        return tuple(str(item) for item in self._config.get(key) or [])

    def _configured_suffixes(self, key: str) -> tuple[str, ...]:
        return tuple(
            suffix if suffix.startswith(".") else f".{suffix}"
            for suffix in (str(item).lower() for item in self._config.get(key) or [])
        )

    def _iter_children(self, directory: Path | None) -> Iterable[Path]:
        if directory is None or not directory.exists() or not directory.is_dir():
            return []
        return list(directory.iterdir())

    def _matches_prefix(self, filename: str, prefixes: tuple[str, ...]) -> bool:
        return bool(prefixes) and any(filename.startswith(prefix) for prefix in prefixes)

    def _matches_suffix(self, filename: str, suffixes: tuple[str, ...]) -> bool:
        lower_name = filename.lower()
        return bool(suffixes) and any(lower_name.endswith(suffix) for suffix in suffixes)

    def _is_older_than(self, path: Path, now: float, max_age_seconds: int) -> bool:
        mtime = self._safe_mtime(path)
        return mtime is not None and now - mtime > max_age_seconds

    def _safe_mtime(self, path: Path) -> float | None:
        try:
            return path.stat().st_mtime
        except OSError:
            return None

    def _latest_tree_mtime(self, path: Path) -> float | None:
        latest = self._safe_mtime(path)
        if latest is None or not path.is_dir():
            return latest
        for root, _dirs, files in os.walk(path):
            for filename in files:
                child_mtime = self._safe_mtime(Path(root) / filename)
                if child_mtime is not None:
                    latest = max(latest, child_mtime)
        return latest

    def _path_size(self, path: Path) -> int:
        if path.is_file():
            try:
                return path.stat().st_size
            except OSError:
                return 0

        total = 0
        if path.is_dir():
            for root, _dirs, files in os.walk(path):
                for filename in files:
                    try:
                        total += (Path(root) / filename).stat().st_size
                    except OSError:
                        continue
        return total

    def _format_timestamp(self, timestamp: float) -> str:
        return _dt.datetime.fromtimestamp(timestamp, tz=_dt.timezone.utc).isoformat()
