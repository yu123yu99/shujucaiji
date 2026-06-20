from __future__ import annotations

import json
import os
import re
import shutil
import zipfile
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import PurePosixPath
from typing import Any, Dict

from src.assets.dataset_snapshot import AssetDatasetSnapshotService
from src.assets.storage_quality import resolve_local_path
from src.exporter.base_exporter import BaseDatasetExporter


class ManifestDatasetExporter(BaseDatasetExporter):
    """Export annotated assets without imposing a modality-specific schema."""

    def __init__(self, config_manager, db_manager, *, workspace_id: str | None = None):
        super().__init__(config_manager, db_manager)
        self.workspace_id = workspace_id

    def export(self) -> str:
        snapshot = AssetDatasetSnapshotService(
            self.config,
            self.db,
        ).create_snapshot(include_legacy=True, workspace_id=self.workspace_id)
        samples = snapshot["samples"]
        if not samples:
            raise ValueError("No annotated assets are available for Manifest export.")

        temp_dir = self._make_temp_export_dir("manifest")
        try:
            export_root = os.path.join(temp_dir, "manifest_export")
            os.makedirs(export_root, exist_ok=True)
            packaged_samples = [
                self._package_sample(export_root, sample)
                for sample in samples
            ]
            self._write_jsonl(
                os.path.join(export_root, self._required_text("export.manifest.filename")),
                packaged_samples,
            )
            self._write_metadata(
                os.path.join(
                    export_root,
                    self._required_text("export.manifest.metadata_filename"),
                ),
                snapshot,
                packaged_samples,
            )

            with self._atomic_export_zip_paths("manifest") as (
                temp_zip_path,
                zip_path,
            ):
                with zipfile.ZipFile(
                    temp_zip_path,
                    "w",
                    zipfile.ZIP_DEFLATED,
                ) as archive:
                    for root, _, files in os.walk(export_root):
                        for filename in files:
                            file_path = os.path.join(root, filename)
                            archive.write(
                                file_path,
                                os.path.relpath(file_path, export_root),
                            )
            return zip_path
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)

    def _package_sample(
        self,
        export_root: str,
        sample: Dict[str, Any],
    ) -> Dict[str, Any]:
        packaged = deepcopy(sample)
        packaged["archive_path"] = None
        if not bool(self._required_config("export.manifest.include_local_files")):
            return packaged

        local_path = resolve_local_path(sample.get("uri"))
        if not local_path or not os.path.isfile(local_path):
            return packaged

        archive_path = self._archive_path(sample, local_path)
        destination = os.path.join(export_root, *PurePosixPath(archive_path).parts)
        os.makedirs(os.path.dirname(destination), exist_ok=True)
        shutil.copy2(local_path, destination)
        packaged["archive_path"] = archive_path
        return packaged

    def _archive_path(self, sample: Dict[str, Any], local_path: str) -> str:
        asset_subdir = self._safe_path_token(
            self._required_text("export.manifest.assets_subdir")
        )
        modality = self._safe_path_token(sample.get("modality") or "binary")
        asset_id = self._safe_path_token(sample.get("asset_id") or "asset")
        extension = os.path.splitext(local_path)[1].lower()
        return str(PurePosixPath(asset_subdir, modality, f"{asset_id}{extension}"))

    def _write_jsonl(
        self,
        path: str,
        samples: list[Dict[str, Any]],
    ) -> None:
        with open(path, "w", encoding="utf-8", newline="\n") as manifest_file:
            for sample in samples:
                manifest_file.write(
                    json.dumps(sample, ensure_ascii=False, sort_keys=True)
                )
                manifest_file.write("\n")

    def _write_metadata(
        self,
        path: str,
        snapshot: Dict[str, Any],
        samples: list[Dict[str, Any]],
    ) -> None:
        payload = {
            "format": "manifest",
            "schema_version": self._required_text(
                "export.manifest.schema_version"
            ),
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "sample_count": len(samples),
            "annotation_count": snapshot["annotation_count"],
            "modality_distribution": snapshot["modality_distribution"],
            "annotation_type_distribution": snapshot[
                "annotation_type_distribution"
            ],
            "label_distribution": snapshot["label_distribution"],
            "external_asset_count": snapshot["external_asset_count"],
            "missing_file_assets": snapshot["missing_file_assets"],
            "workspace_id": snapshot.get("workspace_id"),
            "lineage_sample_count": self._lineage_sample_count(samples),
        }
        with open(path, "w", encoding="utf-8", newline="\n") as metadata_file:
            json.dump(
                payload,
                metadata_file,
                ensure_ascii=False,
                indent=2,
                sort_keys=True,
            )

    def _required_config(self, key: str) -> Any:
        value = self.config.get(key)
        if value is None:
            raise ValueError(f"Missing required configuration: {key}")
        return value

    def _lineage_sample_count(self, samples: list[Dict[str, Any]]) -> int:
        count = 0
        for sample in samples:
            lineage = sample.get("lineage") or {}
            if (
                lineage.get("parent_asset_id")
                or lineage.get("derived_asset_ids")
                or lineage.get("processing")
            ):
                count += 1
        return count

    def _required_text(self, key: str) -> str:
        value = str(self._required_config(key)).strip()
        if not value:
            raise ValueError(f"Configuration '{key}' must not be empty.")
        return value

    def _safe_path_token(self, value: Any) -> str:
        token = re.sub(r"[^A-Za-z0-9._-]+", "_", str(value or "").strip())
        return token.strip("._") or "asset"
