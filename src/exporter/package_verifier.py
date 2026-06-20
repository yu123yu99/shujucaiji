from __future__ import annotations

import hashlib
import json
import os
import re
import zipfile
from collections import Counter
from pathlib import Path, PurePosixPath
from typing import Any, Dict, Iterable


class ExportPackageVerifier:
    """Validate exported dataset archives before training-data handoff."""

    def __init__(self, config: Any):
        self.config = config
        self.enabled = self._required_bool(
            "export.package_verification.enabled"
        )
        self.allowed_extensions = {
            self._normalize_extension(value)
            for value in self._required_list(
                "export.package_verification.allowed_extensions"
            )
        }
        self.max_entries = self._positive_int(
            "export.package_verification.max_entries"
        )
        self.max_total_uncompressed_bytes = self._positive_int(
            "export.package_verification.max_total_uncompressed_bytes"
        )
        self.max_compression_ratio = self._positive_float(
            "export.package_verification.max_compression_ratio"
        )
        self.max_manifest_bytes = self._positive_int(
            "export.package_verification.max_manifest_bytes"
        )
        self.hash_chunk_size_bytes = self._positive_int(
            "export.package_verification.hash_chunk_size_bytes"
        )
        self.manifest_filename = self._required_text(
            "export.manifest.filename"
        )
        self.metadata_filename = self._required_text(
            "export.manifest.metadata_filename"
        )

    def verify(
        self,
        package_path: str | os.PathLike[str],
        *,
        format_type: str,
        expected_samples: Iterable[Dict[str, Any]],
    ) -> Dict[str, Any]:
        path = Path(package_path)
        fmt = str(format_type or "").strip().lower()
        expected_rows = [
            row for row in expected_samples if isinstance(row, dict)
        ]
        report = self._base_report(path, fmt, len(expected_rows))
        if not self.enabled:
            report.update({"valid": True, "skipped": True})
            return report

        if not path.exists() or not path.is_file():
            self._error(report, "package_missing", "导出数据包不存在。")
            return report
        report["checks"]["package_exists"] = True

        size_bytes = path.stat().st_size
        report["size_bytes"] = size_bytes
        if size_bytes <= 0:
            self._error(report, "package_empty", "导出数据包为空。")
            return report
        report["checks"]["package_non_empty"] = True

        extension = path.suffix.lower()
        if extension not in self.allowed_extensions:
            self._error(
                report,
                "unsupported_package_extension",
                f"导出数据包扩展名 '{extension}' 不在允许列表中。",
            )
            return report
        report["checks"]["extension_allowed"] = True
        report["sha256"] = self._sha256(path)

        try:
            with zipfile.ZipFile(path, "r") as archive:
                report["checks"]["zip_readable"] = True
                self._verify_archive(report, archive)
                if fmt == "manifest" and not report["errors"]:
                    self._verify_manifest(
                        report,
                        archive,
                        expected_rows=expected_rows,
                    )
        except (zipfile.BadZipFile, OSError, RuntimeError):
            self._error(report, "invalid_zip", "导出数据包不是有效的 ZIP 文件。")

        report["valid"] = not report["errors"]
        return report

    def _verify_archive(
        self,
        report: Dict[str, Any],
        archive: zipfile.ZipFile,
    ) -> None:
        entries = archive.infolist()
        report["entry_count"] = len(entries)
        names = [entry.filename for entry in entries]

        if len(entries) > self.max_entries:
            self._error(
                report,
                "too_many_entries",
                f"压缩包条目数超过配置上限 {self.max_entries}。",
            )
        else:
            report["checks"]["entry_count_within_limit"] = True

        name_counts = Counter(names)
        duplicate_names = sorted(
            name for name, count in name_counts.items() if count > 1
        )
        if duplicate_names:
            self._error(
                report,
                "duplicate_archive_entry",
                f"压缩包存在重复条目：{duplicate_names[0]}。",
            )
        else:
            report["checks"]["archive_entries_unique"] = True

        unsafe_names = [name for name in names if not self._is_safe_entry(name)]
        if unsafe_names:
            self._error(
                report,
                "unsafe_archive_path",
                f"压缩包包含不安全路径：{unsafe_names[0]}。",
            )
        else:
            report["checks"]["archive_paths_safe"] = True

        total_uncompressed = sum(int(entry.file_size or 0) for entry in entries)
        total_compressed = sum(int(entry.compress_size or 0) for entry in entries)
        report["total_uncompressed_bytes"] = total_uncompressed
        if total_uncompressed > self.max_total_uncompressed_bytes:
            self._error(
                report,
                "uncompressed_size_limit",
                "压缩包解压后总大小超过配置上限。",
            )
        else:
            report["checks"]["uncompressed_size_within_limit"] = True

        compression_ratio = total_uncompressed / max(total_compressed, 1)
        report["compression_ratio"] = round(compression_ratio, 6)
        if compression_ratio > self.max_compression_ratio:
            self._error(
                report,
                "compression_ratio_limit",
                "压缩包压缩比超过配置上限，可能存在异常膨胀风险。",
            )
        else:
            report["checks"]["compression_ratio_within_limit"] = True

        if report["errors"]:
            return
        corrupt_entry = archive.testzip()
        if corrupt_entry:
            self._error(
                report,
                "corrupt_archive_entry",
                f"压缩包条目校验失败：{corrupt_entry}。",
            )
        else:
            report["checks"]["archive_integrity"] = True

    def _verify_manifest(
        self,
        report: Dict[str, Any],
        archive: zipfile.ZipFile,
        *,
        expected_rows: list[Dict[str, Any]],
    ) -> None:
        report["checks"].update({
            "required_entries_present": False,
            "metadata_valid": False,
            "manifest_valid": False,
            "sample_count_matches": False,
            "asset_ids_unique": False,
            "expected_assets_match": False,
            "archive_references_complete": False,
        })
        names = set(archive.namelist())
        required_names = {self.metadata_filename, self.manifest_filename}
        missing_required = sorted(required_names - names)
        if missing_required:
            self._error(
                report,
                "missing_required_entry",
                f"Manifest 数据包缺少必需文件：{missing_required[0]}。",
            )
            return
        report["checks"]["required_entries_present"] = True

        metadata = self._read_json_entry(
            report,
            archive,
            self.metadata_filename,
            error_code="invalid_metadata_json",
        )
        rows = self._read_jsonl_entry(report, archive, self.manifest_filename)
        if metadata is None or rows is None:
            return
        report["checks"]["metadata_valid"] = True
        report["checks"]["manifest_valid"] = True
        report["manifest_sample_count"] = len(rows)

        metadata_count = metadata.get("sample_count")
        if (
            not isinstance(metadata_count, int)
            or metadata_count != len(rows)
            or len(rows) != len(expected_rows)
        ):
            self._error(
                report,
                "sample_count_mismatch",
                "Manifest 元数据、清单行数与预期样本数不一致。",
            )
        else:
            report["checks"]["sample_count_matches"] = True

        asset_ids = [str(row.get("asset_id") or "").strip() for row in rows]
        if any(not asset_id for asset_id in asset_ids):
            self._error(
                report,
                "missing_asset_id",
                "Manifest 样本缺少 asset_id。",
            )
        elif len(asset_ids) != len(set(asset_ids)):
            self._error(
                report,
                "duplicate_asset_id",
                "Manifest 包含重复 asset_id。",
            )
        else:
            report["checks"]["asset_ids_unique"] = True

        expected_asset_ids = {
            str(row.get("asset_id") or "").strip()
            for row in expected_rows
            if str(row.get("asset_id") or "").strip()
        }
        if set(asset_ids) != expected_asset_ids:
            self._error(
                report,
                "expected_asset_mismatch",
                "Manifest 中的资产集合与数据集版本快照不一致。",
            )
        else:
            report["checks"]["expected_assets_match"] = True

        missing_archive_paths = [
            str(row.get("archive_path"))
            for row in rows
            if row.get("archive_path")
            and str(row.get("archive_path")) not in names
        ]
        if missing_archive_paths:
            self._error(
                report,
                "missing_archive_asset",
                f"Manifest 引用的归档文件不存在：{missing_archive_paths[0]}。",
            )
        else:
            report["checks"]["archive_references_complete"] = True

    def _read_json_entry(
        self,
        report: Dict[str, Any],
        archive: zipfile.ZipFile,
        name: str,
        *,
        error_code: str,
    ) -> Dict[str, Any] | None:
        info = archive.getinfo(name)
        if info.file_size > self.max_manifest_bytes:
            self._error(
                report,
                "manifest_entry_too_large",
                f"Manifest 文件 '{name}' 超过配置大小上限。",
            )
            return None
        try:
            payload = json.loads(archive.read(name).decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            self._error(report, error_code, f"Manifest 文件 '{name}' 不是有效 JSON。")
            return None
        if not isinstance(payload, dict):
            self._error(report, error_code, f"Manifest 文件 '{name}' 必须是 JSON 对象。")
            return None
        return payload

    def _read_jsonl_entry(
        self,
        report: Dict[str, Any],
        archive: zipfile.ZipFile,
        name: str,
    ) -> list[Dict[str, Any]] | None:
        info = archive.getinfo(name)
        if info.file_size > self.max_manifest_bytes:
            self._error(
                report,
                "manifest_entry_too_large",
                f"Manifest 文件 '{name}' 超过配置大小上限。",
            )
            return None
        try:
            lines = archive.read(name).decode("utf-8").splitlines()
            rows = [json.loads(line) for line in lines if line.strip()]
        except (UnicodeDecodeError, json.JSONDecodeError):
            self._error(
                report,
                "invalid_manifest_json",
                f"Manifest 文件 '{name}' 包含无效 JSONL。",
            )
            return None
        if any(not isinstance(row, dict) for row in rows):
            self._error(
                report,
                "invalid_manifest_json",
                f"Manifest 文件 '{name}' 每行必须是 JSON 对象。",
            )
            return None
        return rows

    def _base_report(
        self,
        path: Path,
        format_type: str,
        expected_sample_count: int,
    ) -> Dict[str, Any]:
        return {
            "valid": False,
            "skipped": False,
            "format": format_type,
            "path": str(path),
            "filename": path.name,
            "size_bytes": 0,
            "sha256": None,
            "entry_count": 0,
            "total_uncompressed_bytes": 0,
            "compression_ratio": 0.0,
            "manifest_sample_count": None,
            "expected_sample_count": expected_sample_count,
            "checks": {
                "package_exists": False,
                "package_non_empty": False,
                "extension_allowed": False,
                "zip_readable": False,
                "entry_count_within_limit": False,
                "archive_entries_unique": False,
                "archive_paths_safe": False,
                "uncompressed_size_within_limit": False,
                "compression_ratio_within_limit": False,
                "archive_integrity": False,
            },
            "errors": [],
            "warnings": [],
        }

    def _sha256(self, path: Path) -> str:
        digest = hashlib.sha256()
        with path.open("rb") as package_file:
            while chunk := package_file.read(self.hash_chunk_size_bytes):
                digest.update(chunk)
        return digest.hexdigest()

    @staticmethod
    def _is_safe_entry(name: str) -> bool:
        normalized = str(name or "").replace("\\", "/")
        if not normalized or normalized.startswith("/"):
            return False
        if re.match(r"^[A-Za-z]:/", normalized):
            return False
        parts = PurePosixPath(normalized).parts
        return ".." not in parts

    @staticmethod
    def _error(
        report: Dict[str, Any],
        code: str,
        message: str,
    ) -> None:
        report["errors"].append({"code": code, "message": message})

    @staticmethod
    def _normalize_extension(value: Any) -> str:
        text = str(value or "").strip().lower()
        return text if text.startswith(".") else f".{text}"

    def _required_text(self, key: str) -> str:
        value = str(self.config.get(key) or "").strip()
        if not value:
            raise ValueError(f"Configuration '{key}' must not be empty.")
        return value

    def _required_list(self, key: str) -> list[Any]:
        value = self.config.get(key)
        if not isinstance(value, list) or not value:
            raise ValueError(f"Configuration '{key}' must be a non-empty list.")
        return value

    def _required_bool(self, key: str) -> bool:
        value = self.config.get(key)
        if not isinstance(value, bool):
            raise ValueError(f"Configuration '{key}' must be a boolean.")
        return value

    def _positive_int(self, key: str) -> int:
        value = self.config.get(key)
        if value is None or int(value) <= 0:
            raise ValueError(f"Configuration '{key}' must be a positive integer.")
        return int(value)

    def _positive_float(self, key: str) -> float:
        value = self.config.get(key)
        if value is None or float(value) <= 0:
            raise ValueError(f"Configuration '{key}' must be positive.")
        return float(value)
