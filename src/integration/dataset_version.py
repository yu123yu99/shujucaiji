#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
数据集版本快照服务。

将一次流水线 manifest 固化为可追踪、可复用的训练候选数据集版本。
"""
from __future__ import annotations

import hashlib
import json
import os
from copy import deepcopy
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from src.assets.catalog import AssetNotFoundError
from src.assets.dataset_snapshot import AssetDatasetSnapshotService
from src.config.config_manager import ConfigManager
from src.db.db_manager import DBManager
from src.exporter.dataset_exporter import DatasetExporter
from src.exporter.export_readiness import ExportReadinessService
from src.exporter.package_verifier import ExportPackageVerifier


class DatasetVersionService:
    """管理由流水线运行结果派生出的数据集版本快照。"""

    def __init__(self, config_manager: ConfigManager, db_manager: DBManager):
        self.config = config_manager
        self.db = db_manager

    def create_from_pipeline(
        self,
        task_id: str,
        name: str,
        description: Optional[str] = None,
    ) -> Dict[str, Any]:
        manifest = self._load_pipeline_manifest(task_id)
        created_at = self._now()
        version_id = self._build_version_id(task_id, name, created_at)
        version_path = self._resolve_version_path(version_id)
        samples = deepcopy(manifest.get("samples") or [])
        export_artifact = deepcopy((manifest.get("artifacts") or {}).get("export") or {})
        export_format = (
            export_artifact.get("format")
            or (manifest.get("summary") or {}).get("export_format")
            or manifest.get("request", {}).get("export_format")
        )
        self._attach_export_verification(
            export_artifact,
            samples=samples,
            format_type=export_format,
        )
        readiness = self._resolve_training_readiness(samples, export_artifact)
        lineage_request = self._sanitize_lineage_request(manifest.get("request") or {})
        workspace_id = lineage_request.get("workspace_id")

        version = {
            "version_id": version_id,
            "name": name,
            "description": description or "",
            "source_type": "pipeline",
            "workspace_id": workspace_id,
            "status": "ready" if readiness["training_ready"] else "not_ready",
            "training_ready": readiness["training_ready"],
            "readiness": readiness,
            "source_task_id": task_id,
            "source_manifest_key": f"pipeline_manifest_{task_id}",
            "created_at": created_at,
            "updated_at": created_at,
            "lineage": {
                "pipeline_manifest": {
                    "task_id": manifest.get("task_id"),
                    "created_at": manifest.get("created_at"),
                    "updated_at": manifest.get("updated_at"),
                    "source": deepcopy(manifest.get("source") or {}),
                    "request": lineage_request,
                }
            },
            "summary": {
                "sample_count": len(samples),
                "prelabel_count": (manifest.get("summary") or {}).get("prelabel_count", 0),
                "export_format": export_format,
                "workspace_id": workspace_id,
            },
            "samples": samples,
            "artifacts": {
                "export": export_artifact,
            },
            "version_path": version_path,
        }
        version["artifacts"]["handoff"] = self._write_handoff_manifest(version)

        self._persist_version(version)
        return version

    def create_from_current_dataset(
        self,
        name: str,
        export_format: str,
        description: Optional[str] = None,
        workspace_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        fmt = (export_format or "").lower()
        normalized_workspace = self._validate_workspace_id(workspace_id)
        if normalized_workspace and fmt != "manifest":
            raise ValueError(
                "Workspace-scoped current dataset versions currently require "
                "the manifest export format."
            )
        export_readiness = ExportReadinessService(self.config).evaluate(
            self.db,
            fmt,
            workspace_id=normalized_workspace,
        )
        if not export_readiness["ready"]:
            blockers = export_readiness.get("blockers") or ["Current dataset is not ready for export."]
            raise ValueError(" ".join(str(item) for item in blockers))

        zip_path = self._export_current_dataset(fmt, normalized_workspace)
        if not os.path.exists(zip_path):
            raise FileNotFoundError("Export zip file was not generated.")

        created_at = self._now()
        version_id = self._build_version_id(
            f"current_dataset:{fmt}:{normalized_workspace or 'global'}",
            name,
            created_at,
        )
        version_path = self._resolve_version_path(version_id)
        annotation_quality: Dict[str, Any] = {}
        if fmt == "manifest":
            dataset_snapshot = AssetDatasetSnapshotService(
                self.config,
                self.db,
            ).create_snapshot(
                include_legacy=True,
                workspace_id=normalized_workspace,
            )
            samples = deepcopy(dataset_snapshot.get("samples") or [])
            annotation_quality = deepcopy(
                dataset_snapshot.get("annotation_quality") or {}
            )
        else:
            samples = self._snapshot_current_dataset_samples(
                fmt,
                workspace_id=normalized_workspace,
            )
        export_artifact = {
            "format": fmt,
            "path": zip_path,
            "filename": os.path.basename(zip_path),
            "workspace_id": normalized_workspace,
        }
        self._attach_export_verification(
            export_artifact,
            samples=samples,
            format_type=fmt,
        )
        readiness = self._resolve_training_readiness(samples, export_artifact)

        version = {
            "version_id": version_id,
            "name": name,
            "description": description or "",
            "source_type": "current_dataset",
            "workspace_id": normalized_workspace,
            "status": "ready" if readiness["training_ready"] else "not_ready",
            "training_ready": readiness["training_ready"],
            "readiness": readiness,
            "source_task_id": None,
            "source_manifest_key": None,
            "created_at": created_at,
            "updated_at": created_at,
            "lineage": {
                "current_dataset": {
                    "export_format": fmt,
                    "workspace_id": normalized_workspace,
                    "export_readiness": export_readiness,
                }
            },
            "summary": {
                "sample_count": len(samples),
                "prelabel_count": self._count_prelabeled_annotations(samples),
                "export_format": fmt,
                "modality_distribution": self._summarize_modalities(samples),
                "workspace_id": normalized_workspace,
                **(
                    {"annotation_quality": annotation_quality}
                    if annotation_quality
                    else {}
                ),
            },
            "samples": samples,
            "artifacts": {
                "export": export_artifact,
            },
            "version_path": version_path,
        }
        version["artifacts"]["handoff"] = self._write_handoff_manifest(version)

        self._persist_version(version)
        return version

    def get_version(self, version_id: str) -> Optional[Dict[str, Any]]:
        persisted = self._load_persisted_version(version_id)
        if persisted:
            return persisted

        val = self.db.get_system_status(self._version_status_key(version_id))
        if not val:
            return None
        return json.loads(val)

    def get_training_summary(self, version_id: str) -> Optional[Dict[str, Any]]:
        version = self.get_version(version_id)
        if not version:
            return None

        samples = version.get("samples") or []
        summary = version.get("summary") or {}
        readiness = deepcopy(version.get("readiness") or {})
        export_artifact = deepcopy((version.get("artifacts") or {}).get("export") or {})
        export_path = export_artifact.get("path")
        export_artifact["exists"] = bool(export_path and os.path.exists(str(export_path)))
        handoff_artifact = deepcopy((version.get("artifacts") or {}).get("handoff") or {})
        handoff_path = handoff_artifact.get("path")
        handoff_artifact["exists"] = bool(
            handoff_path and os.path.exists(str(handoff_path))
        )

        label_distribution, annotation_type_distribution, annotation_count = (
            self._summarize_training_samples(samples)
        )
        training_ready = version.get("training_ready")
        if training_ready is None:
            training_ready = readiness.get("training_ready", False)

        return {
            "version_id": version.get("version_id"),
            "name": version.get("name") or "",
            "description": version.get("description") or "",
            "source_type": version.get("source_type") or self._infer_source_type(version),
            "workspace_id": version.get("workspace_id"),
            "source_task_id": version.get("source_task_id"),
            "status": version.get("status") or "unknown",
            "training_ready": bool(training_ready),
            "created_at": version.get("created_at"),
            "updated_at": version.get("updated_at"),
            "sample_count": self._resolve_sample_count(summary, readiness, samples),
            "annotation_count": annotation_count,
            "export_format": export_artifact.get("format") or summary.get("export_format"),
            "modality_distribution": deepcopy(
                summary.get("modality_distribution")
                or self._summarize_modalities(samples)
            ),
            "label_distribution": label_distribution,
            "annotation_type_distribution": annotation_type_distribution,
            "export_artifact": export_artifact,
            "handoff_artifact": handoff_artifact,
            "readiness": readiness,
            "blockers": deepcopy(readiness.get("blockers") or []),
        }

    def get_lineage_summary(self, version_id: str) -> Optional[Dict[str, Any]]:
        version = self.get_version(version_id)
        if not version:
            return None

        source_type = version.get("source_type") or self._infer_source_type(version)
        manifest_key = version.get("source_manifest_key")
        manifest = self._load_manifest_by_key(manifest_key)
        samples = version.get("samples") or []
        summary = version.get("summary") or {}
        readiness = deepcopy(version.get("readiness") or {})
        export_artifact = deepcopy((version.get("artifacts") or {}).get("export") or {})
        export_path = export_artifact.get("path")
        export_artifact["exists"] = bool(export_path and os.path.exists(str(export_path)))
        label_distribution, annotation_type_distribution, annotation_count = (
            self._summarize_training_samples(samples)
        )
        modality_distribution = self._version_modality_distribution(version)

        return {
            "version_id": version.get("version_id"),
            "name": version.get("name") or "",
            "description": version.get("description") or "",
            "workspace_id": version.get("workspace_id"),
            "status": version.get("status") or "unknown",
            "training_ready": bool(version.get("training_ready")),
            "created_at": version.get("created_at"),
            "updated_at": version.get("updated_at"),
            "source": self._build_lineage_source(
                version,
                manifest,
                source_type,
                modality_distribution,
            ),
            "request": self._build_lineage_request(version, manifest, source_type),
            "stages": self._build_lineage_stages(version, manifest, source_type),
            "summary": {
                "sample_count": self._resolve_sample_count(summary, readiness, samples),
                "annotation_count": annotation_count,
                "prelabel_count": self._safe_int(summary.get("prelabel_count"), 0),
                "export_format": export_artifact.get("format") or summary.get("export_format"),
                "modality_distribution": modality_distribution,
                "label_distribution": label_distribution,
                "annotation_type_distribution": annotation_type_distribution,
            },
            "artifacts": {
                "export": export_artifact,
                "manifest": self._build_manifest_artifact(manifest_key, manifest),
                "version": self._build_version_artifact(version),
            },
            "readiness": readiness,
            "blockers": deepcopy(readiness.get("blockers") or []),
        }

    def _write_handoff_manifest(self, version: Dict[str, Any]) -> Dict[str, Any]:
        path = self._resolve_handoff_manifest_path(version["version_id"], version["version_path"])
        payload = self._build_handoff_manifest_payload(version)
        tmp_path = f"{path}.tmp"
        with open(tmp_path, "w", encoding="utf-8", newline="\n") as handoff_file:
            json.dump(payload, handoff_file, ensure_ascii=False, indent=2, sort_keys=True)
            handoff_file.write("\n")
        os.replace(tmp_path, path)
        handoff = payload["handoff"]
        return {
            "schema_version": payload["schema_version"],
            "purpose": payload["purpose"],
            "handoff_ready": payload["handoff_ready"],
            "platform_role": handoff["platform_role"],
            "in_platform_training": handoff["in_platform_training"],
            "path": path,
            "filename": os.path.basename(path),
        }

    def _build_handoff_manifest_payload(
        self,
        version: Dict[str, Any],
    ) -> Dict[str, Any]:
        summary = deepcopy(version.get("summary") or {})
        readiness = deepcopy(version.get("readiness") or {})
        export_artifact = deepcopy((version.get("artifacts") or {}).get("export") or {})
        verification = deepcopy(export_artifact.get("verification") or {})
        purpose = self._required_text("dataset_versions.handoff_manifest_purpose")
        platform_role = self._required_text(
            "dataset_versions.handoff_manifest_platform_role"
        )
        in_platform_training = self._required_bool(
            "dataset_versions.handoff_manifest_in_platform_training"
        )
        handoff_ready = bool(version.get("training_ready"))
        return {
            "schema_version": self._required_text(
                "dataset_versions.handoff_manifest_schema_version"
            ),
            "purpose": purpose,
            "version_id": version.get("version_id"),
            "name": version.get("name") or "",
            "description": version.get("description") or "",
            "source_type": version.get("source_type") or self._infer_source_type(version),
            "workspace_id": version.get("workspace_id"),
            "created_at": version.get("created_at"),
            "updated_at": version.get("updated_at"),
            "handoff_ready": handoff_ready,
            "training_ready": handoff_ready,
            "handoff": {
                "purpose": purpose,
                "platform_role": platform_role,
                "in_platform_training": in_platform_training,
                "ready": handoff_ready,
            },
            "readiness": readiness,
            "summary": summary,
            "export": {
                "format": export_artifact.get("format") or summary.get("export_format"),
                "path": export_artifact.get("path"),
                "filename": export_artifact.get("filename"),
                "workspace_id": export_artifact.get("workspace_id"),
                "sha256": verification.get("sha256"),
                "verification": verification,
            },
            "version": {
                "path": version.get("version_path"),
                "status": version.get("status") or "unknown",
            },
            "samples": [
                self._build_handoff_sample_reference(sample, index)
                for index, sample in enumerate(version.get("samples") or [])
                if isinstance(sample, dict)
            ],
        }

    def _build_handoff_sample_reference(
        self,
        sample: Dict[str, Any],
        index: int,
    ) -> Dict[str, Any]:
        return {
            "sample_key": self._handoff_sample_key(sample, index),
            "asset_id": sample.get("asset_id"),
            "image_id": sample.get("image_id"),
            "modality": self._sample_modality(sample),
            "annotation_count": self._safe_int(sample.get("annotation_count"), 0),
            "annotation_types": self._iter_text_values(sample.get("annotation_types")),
            "labels": self._iter_text_values(sample.get("labels")),
            "lineage": deepcopy(sample.get("lineage") or {}),
        }

    def _handoff_sample_key(self, sample: Dict[str, Any], index: int) -> str:
        asset_id = str(sample.get("asset_id") or "").strip()
        if asset_id:
            return f"asset:{asset_id}"
        image_id = sample.get("image_id")
        if image_id is not None and str(image_id).strip():
            return f"image:{image_id}"
        return f"sample:{index}"

    def _sample_modality(self, sample: Dict[str, Any]) -> str:
        modality = str(sample.get("modality") or "").strip()
        if modality:
            return modality
        if sample.get("image_id") is not None:
            return "image"
        return "unknown"

    def _resolve_handoff_manifest_path(self, version_id: str, version_path: str) -> str:
        suffix = self._safe_handoff_suffix(
            self._required_text("dataset_versions.handoff_manifest_suffix")
        )
        version_dir = os.path.dirname(version_path)
        os.makedirs(version_dir, exist_ok=True)
        safe_version_id = os.path.basename(str(version_id))
        return os.path.join(version_dir, f"{safe_version_id}{suffix}")

    def _safe_handoff_suffix(self, suffix: str) -> str:
        safe_suffix = os.path.basename(suffix)
        if safe_suffix != suffix or safe_suffix in {"", ".", ".."}:
            raise ValueError(
                "Configuration 'dataset_versions.handoff_manifest_suffix' must be a safe filename suffix."
            )
        return safe_suffix

    def list_versions(
        self,
        *,
        workspace_id: Optional[str] = None,
    ) -> list[Dict[str, Any]]:
        normalized_workspace = self._validate_workspace_id(workspace_id)
        versions_by_id: Dict[str, Dict[str, Any]] = {}
        for version in self._list_persisted_versions(normalized_workspace):
            version_id = version.get("version_id")
            if version_id:
                versions_by_id[str(version_id)] = version

        for raw_value in self._iter_version_payloads():
            try:
                version = json.loads(raw_value)
            except (TypeError, json.JSONDecodeError):
                continue
            if (
                normalized_workspace
                and version.get("workspace_id") != normalized_workspace
            ):
                continue
            version_id = version.get("version_id")
            if version_id and str(version_id) in versions_by_id:
                continue
            versions_by_id[str(version_id or len(versions_by_id))] = version

        versions = list(versions_by_id.values())
        versions.sort(key=lambda item: item.get("created_at") or "", reverse=True)
        return versions

    def _load_pipeline_manifest(self, task_id: str) -> Dict[str, Any]:
        val = self.db.get_system_status(f"pipeline_manifest_{task_id}")
        if not val:
            raise ValueError("未找到指定任务 ID 的流水线运行清单。")
        return json.loads(val)

    def _load_manifest_by_key(self, manifest_key: Optional[str]) -> Optional[Dict[str, Any]]:
        if not manifest_key:
            return None
        val = self.db.get_system_status(manifest_key)
        if not val:
            return None
        try:
            return json.loads(val)
        except json.JSONDecodeError:
            return None

    def _snapshot_current_dataset_samples(
        self,
        export_format: Optional[str] = None,
        *,
        workspace_id: Optional[str] = None,
    ) -> list[Dict[str, Any]]:
        if str(export_format or "").strip().lower() == "manifest":
            return AssetDatasetSnapshotService(
                self.config,
                self.db,
            ).create_snapshot(
                include_legacy=True,
                workspace_id=workspace_id,
            )["samples"]

        try:
            images = list(self.db.get_all_images(include_missing=True))
        except TypeError:
            images = list(self.db.get_all_images())

        samples = []
        for image in images:
            image_id = image.get("id")
            local_path = image.get("local_path")
            if image_id is None or image.get("file_available") is False:
                continue
            if not local_path or not os.path.exists(local_path):
                continue

            annotations = self._snapshot_annotations_for_image(int(image_id))
            if not annotations:
                continue

            labels = sorted(
                {
                    str(annotation.get("label")).strip()
                    for annotation in annotations
                    if str(annotation.get("label") or "").strip()
                }
            )
            annotation_types = sorted(
                {
                    str(annotation.get("annotation_type")).strip()
                    for annotation in annotations
                    if str(annotation.get("annotation_type") or "").strip()
                }
            )
            samples.append(
                {
                    "image_id": image_id,
                    "filename": image.get("filename") or os.path.basename(str(local_path)),
                    "local_path": local_path,
                    "status": image.get("status") or "labeled",
                    "annotation_count": len(annotations),
                    "annotation_types": annotation_types,
                    "labels": labels,
                    "annotations": annotations,
                }
            )
        return samples

    def _summarize_modalities(
        self,
        samples: list[Dict[str, Any]],
    ) -> Dict[str, int]:
        distribution: Dict[str, int] = {}
        for sample in samples:
            modality = str(
                sample.get("modality")
                or ("image" if sample.get("image_id") is not None else "")
            ).strip()
            if modality:
                distribution[modality] = distribution.get(modality, 0) + 1
        return dict(sorted(distribution.items()))

    def _version_modality_distribution(self, version: Dict[str, Any]) -> Dict[str, int]:
        summary = version.get("summary") or {}
        configured = summary.get("modality_distribution")
        if isinstance(configured, dict):
            distribution = {
                str(modality).strip().lower(): self._safe_int(count, 0)
                for modality, count in configured.items()
                if str(modality or "").strip() and self._safe_int(count, 0) > 0
            }
            if distribution:
                return dict(sorted(distribution.items()))
        return self._summarize_modalities(version.get("samples") or [])

    def _media_type_from_distribution(self, distribution: Dict[str, int]) -> str:
        modalities = [
            modality
            for modality, count in sorted(distribution.items())
            if self._safe_int(count, 0) > 0
        ]
        return modalities[0] if len(modalities) == 1 else "mixed"

    def _snapshot_annotations_for_image(self, image_id: int) -> list[Dict[str, Any]]:
        annotations = self.db.get_annotations_for_image(image_id)
        return [
            {
                key: deepcopy(value)
                for key, value in annotation.items()
                if key not in {"id", "image_id"}
            }
            for annotation in annotations
        ]

    def _count_prelabeled_annotations(self, samples: list[Dict[str, Any]]) -> int:
        return sum(
            1
            for sample in samples
            for annotation in sample.get("annotations", [])
            if annotation.get("is_ai_prelabeled") or annotation.get("is_ai")
        )

    def _summarize_training_samples(
        self,
        samples: list[Dict[str, Any]],
    ) -> tuple[Dict[str, int], Dict[str, int], int]:
        label_distribution: Dict[str, int] = {}
        annotation_type_distribution: Dict[str, int] = {}
        annotation_count = 0

        for sample in samples:
            annotations = [
                annotation
                for annotation in sample.get("annotations", [])
                if isinstance(annotation, dict)
            ]
            if annotations:
                annotation_count += len(annotations)
                for annotation in annotations:
                    self._increment_distribution(label_distribution, annotation.get("label"))
                    self._increment_distribution(
                        annotation_type_distribution,
                        annotation.get("annotation_type"),
                    )
                continue

            annotation_count += self._safe_int(sample.get("annotation_count"), 0)
            for label in self._iter_text_values(sample.get("labels")):
                self._increment_distribution(label_distribution, label)
            for annotation_type in self._iter_text_values(sample.get("annotation_types")):
                self._increment_distribution(annotation_type_distribution, annotation_type)

        return (
            dict(sorted(label_distribution.items())),
            dict(sorted(annotation_type_distribution.items())),
            annotation_count,
        )

    def _resolve_sample_count(
        self,
        summary: Dict[str, Any],
        readiness: Dict[str, Any],
        samples: list[Dict[str, Any]],
    ) -> int:
        if summary.get("sample_count") is not None:
            return self._safe_int(summary.get("sample_count"), len(samples))
        if readiness.get("sample_count") is not None:
            return self._safe_int(readiness.get("sample_count"), len(samples))
        return len(samples)

    def _infer_source_type(self, version: Dict[str, Any]) -> str:
        if version.get("source_task_id"):
            return "pipeline"
        if (version.get("lineage") or {}).get("current_dataset"):
            return "current_dataset"
        return "unknown"

    def _build_lineage_source(
        self,
        version: Dict[str, Any],
        manifest: Optional[Dict[str, Any]],
        source_type: str,
        modality_distribution: Dict[str, int],
    ) -> Dict[str, Any]:
        manifest_source = deepcopy((manifest or {}).get("source") or {})
        version_source = deepcopy(
            (((version.get("lineage") or {}).get("pipeline_manifest") or {}).get("source") or {})
        )
        source = manifest_source or version_source
        if source_type == "pipeline":
            return {
                "type": "pipeline",
                "task_id": version.get("source_task_id") or (manifest or {}).get("task_id"),
                "url": source.get("url"),
                "media_type": source.get("media_type"),
                "created_at": (manifest or {}).get("created_at"),
                "updated_at": (manifest or {}).get("updated_at"),
            }
        if source_type == "current_dataset":
            return {
                "type": "current_dataset",
                "task_id": None,
                "url": None,
                "media_type": self._media_type_from_distribution(modality_distribution),
                "modality_distribution": modality_distribution,
                "workspace_id": version.get("workspace_id"),
                "created_at": version.get("created_at"),
                "updated_at": version.get("updated_at"),
            }
        return {
            "type": "unknown",
            "task_id": version.get("source_task_id"),
            "url": source.get("url"),
            "media_type": source.get("media_type"),
            "created_at": version.get("created_at"),
            "updated_at": version.get("updated_at"),
        }

    def _build_lineage_request(
        self,
        version: Dict[str, Any],
        manifest: Optional[Dict[str, Any]],
        source_type: str,
    ) -> Dict[str, Any]:
        request_payload: Dict[str, Any]
        if manifest:
            request_payload = manifest.get("request") or {}
        else:
            lineage = version.get("lineage") or {}
            if source_type == "current_dataset":
                request_payload = lineage.get("current_dataset") or {}
            else:
                request_payload = (lineage.get("pipeline_manifest") or {}).get("request") or {}

        pipeline_configs = request_payload.get("pipeline_configs") or []
        return {
            "max_count": request_payload.get("max_count"),
            "pipeline_operator_count": len(pipeline_configs) if isinstance(pipeline_configs, list) else 0,
            "pipeline_operators": self._summarize_pipeline_operators(pipeline_configs),
            "prelabel": self._sanitize_prelabel_summary(request_payload.get("prelabel") or {}),
            "export_format": request_payload.get("export_format"),
            "workspace_id": request_payload.get("workspace_id"),
        }

    def _build_lineage_stages(
        self,
        version: Dict[str, Any],
        manifest: Optional[Dict[str, Any]],
        source_type: str,
    ) -> list[Dict[str, Any]]:
        stages: list[Dict[str, Any]] = []
        if manifest and isinstance(manifest.get("stages"), list):
            stages.extend(
                self._normalize_manifest_stage(stage)
                for stage in manifest.get("stages") or []
                if isinstance(stage, dict)
            )
        elif source_type == "current_dataset":
            stages.append({
                "key": "current_dataset",
                "status": "completed",
                "progress": 100,
                "message": "Snapshot created from the current labeled asset library.",
                "timestamp": version.get("created_at"),
            })

        export_artifact = deepcopy((version.get("artifacts") or {}).get("export") or {})
        if export_artifact and not any(stage["key"] == "export" for stage in stages):
            stages.append({
                "key": "export",
                "status": "completed" if export_artifact.get("path") else "missing",
                "progress": 100 if export_artifact.get("path") else 0,
                "message": f"Dataset exported as {export_artifact.get('format') or 'unknown'} format.",
                "timestamp": version.get("created_at"),
            })

        stages.append({
            "key": "dataset_version",
            "status": version.get("status") or "unknown",
            "progress": 100,
            "message": "Dataset snapshot persisted as a reusable training candidate.",
            "timestamp": version.get("created_at"),
        })
        stages.append({
            "key": "training_readiness",
            "status": "ready" if version.get("training_ready") else "blocked",
            "progress": 100 if version.get("training_ready") else 0,
            "message": (
                "Dataset version is ready for training."
                if version.get("training_ready")
                else "Dataset version is not ready for training."
            ),
            "timestamp": version.get("updated_at") or version.get("created_at"),
        })
        return stages

    def _normalize_manifest_stage(self, stage: Dict[str, Any]) -> Dict[str, Any]:
        key = str(stage.get("name") or stage.get("key") or "stage").strip() or "stage"
        return {
            "key": key,
            "status": stage.get("status") or "unknown",
            "progress": self._safe_int(stage.get("progress"), 0),
            "message": stage.get("message") or "",
            "timestamp": stage.get("timestamp"),
            "extra": deepcopy(stage.get("extra") or {}),
        }

    def _build_manifest_artifact(
        self,
        manifest_key: Optional[str],
        manifest: Optional[Dict[str, Any]],
    ) -> Dict[str, Any]:
        manifest_path = (manifest or {}).get("manifest_path")
        return {
            "available": bool(manifest),
            "key": manifest_key,
            "path": manifest_path,
            "exists": bool(manifest_path and os.path.exists(str(manifest_path))),
        }

    def _build_version_artifact(self, version: Dict[str, Any]) -> Dict[str, Any]:
        version_path = version.get("version_path")
        return {
            "path": version_path,
            "exists": bool(version_path and os.path.exists(str(version_path))),
        }

    def _summarize_pipeline_operators(self, pipeline_configs: Any) -> list[Dict[str, Any]]:
        if not isinstance(pipeline_configs, list):
            return []
        operators = []
        for item in pipeline_configs:
            if not isinstance(item, dict):
                continue
            operators.append({
                "id": item.get("id"),
                "type": item.get("type") or item.get("operator") or item.get("name"),
                "enabled": item.get("enabled", True),
            })
        return operators

    def _sanitize_prelabel_summary(self, prelabel: Dict[str, Any]) -> Dict[str, Any]:
        if not isinstance(prelabel, dict):
            return {}
        allowed_fields = {
            "task_type",
            "provider",
            "model",
            "confidence",
            "confidence_threshold",
            "has_prompt",
            "has_question",
        }
        summary = {
            key: deepcopy(value)
            for key, value in prelabel.items()
            if key in allowed_fields
        }
        if "has_prompt" not in summary:
            summary["has_prompt"] = bool(prelabel.get("prompt"))
        if "has_question" not in summary:
            summary["has_question"] = bool(prelabel.get("question"))
        return summary

    def _iter_text_values(self, value: Any) -> list[str]:
        if value is None:
            return []
        if isinstance(value, (list, tuple, set)):
            return [
                str(item).strip()
                for item in value
                if str(item or "").strip()
            ]
        text = str(value).strip()
        return [text] if text else []

    def _increment_distribution(self, distribution: Dict[str, int], value: Any) -> None:
        text = str(value or "").strip()
        if not text:
            return
        distribution[text] = distribution.get(text, 0) + 1

    def _safe_int(self, value: Any, default: int) -> int:
        try:
            return int(value)
        except (TypeError, ValueError):
            return default

    def _required_text(self, key: str) -> str:
        value = str(self.config.get(key) or "").strip()
        if not value:
            raise ValueError(f"Missing required configuration: {key}")
        return value

    def _required_bool(self, key: str) -> bool:
        value = self.config.get(key)
        if not isinstance(value, bool):
            raise ValueError(f"Missing required boolean configuration: {key}")
        return value

    def _export_current_dataset(
        self,
        fmt: str,
        workspace_id: Optional[str],
    ) -> str:
        exporter = DatasetExporter(self.config, self.db)
        if not workspace_id:
            return exporter.export_dataset(fmt)
        return exporter.export_dataset(fmt, workspace_id=workspace_id)

    def _validate_workspace_id(
        self,
        workspace_id: Optional[str],
    ) -> Optional[str]:
        normalized = str(workspace_id or "").strip()
        if not normalized:
            return None
        getter = getattr(self.db, "get_asset_workspace", None)
        if not callable(getter) or not getter(normalized):
            raise AssetNotFoundError(f"Workspace '{normalized}' was not found.")
        return normalized

    def _iter_version_payloads(self) -> list[str]:
        status_key_prefix = self._version_status_key_prefix()
        if hasattr(self.db, "status") and isinstance(getattr(self.db, "status"), dict):
            return [
                value
                for key, value in self.db.status.items()
                if str(key).startswith(status_key_prefix)
            ]

        if hasattr(self.db, "session_scope"):
            from src.db.models import SystemStatusModel

            with self.db.session_scope() as session:
                rows = session.query(SystemStatusModel).filter(
                    SystemStatusModel.key.like(f"{status_key_prefix}%")
                ).all()
                return [row.value for row in rows if row.value]

        return []

    def _now(self) -> str:
        return datetime.now(timezone.utc).isoformat()

    def _build_version_id(self, task_id: str, name: str, created_at: str) -> str:
        digest_source = json.dumps(
            {
                "task_id": task_id,
                "name": name,
                "created_at": created_at,
            },
            ensure_ascii=False,
            sort_keys=True,
        )
        digest = hashlib.sha256(digest_source.encode("utf-8")).hexdigest()
        return f"ds_{digest[:16]}"

    def _resolve_version_path(self, version_id: str) -> str:
        version_dir = self.config.get("storage.dataset_version_dir")
        if not version_dir:
            raise ValueError("Missing required configuration: storage.dataset_version_dir")
        safe_version_id = os.path.basename(str(version_id))
        os.makedirs(version_dir, exist_ok=True)
        return os.path.join(version_dir, f"{safe_version_id}.json")

    def _resolve_training_readiness(
        self,
        samples: list,
        export_artifact: Dict[str, Any],
    ) -> Dict[str, Any]:
        min_samples = self.config.get("dataset_versions.training_ready_min_samples")
        if min_samples is None:
            raise ValueError("Missing required configuration: dataset_versions.training_ready_min_samples")

        blockers = []
        sample_count = len(samples)
        if sample_count < int(min_samples):
            blockers.append(f"样本数 {sample_count} 小于训练准备阈值 {int(min_samples)}。")

        export_path = export_artifact.get("path")
        package_verification = export_artifact.get("verification")
        package_verified = False
        if not export_path:
            blockers.append("缺少已导出的数据集压缩包。")
        elif not os.path.exists(export_path):
            blockers.append("数据集压缩包在磁盘上不存在。")
        elif not isinstance(package_verification, dict):
            blockers.append("数据集压缩包尚未执行完整性验收。")
        elif not bool(package_verification.get("valid")):
            blockers.append("数据集压缩包未通过完整性验收。")
        else:
            package_verified = True

        return {
            "training_ready": not blockers,
            "sample_count": sample_count,
            "min_samples": int(min_samples),
            "package_verified": package_verified,
            "package_verification_errors": list(
                (package_verification or {}).get("errors") or []
            ),
            "blockers": blockers,
        }

    def _attach_export_verification(
        self,
        export_artifact: Dict[str, Any],
        *,
        samples: list[Dict[str, Any]],
        format_type: Any,
    ) -> None:
        export_path = export_artifact.get("path")
        if not export_path:
            return
        export_artifact["verification"] = ExportPackageVerifier(
            self.config
        ).verify(
            str(export_path),
            format_type=str(format_type or export_artifact.get("format") or ""),
            expected_samples=samples,
        )

    def _sanitize_lineage_request(self, request_payload: Dict[str, Any]) -> Dict[str, Any]:
        request_copy = deepcopy(request_payload)
        prelabel = request_copy.get("prelabel")
        if isinstance(prelabel, dict):
            request_copy["prelabel"] = {
                key: value
                for key, value in prelabel.items()
                if "prompt" not in str(key).lower()
            }
        return request_copy

    def _version_status_key(self, version_id: str) -> str:
        return f"{self._version_status_key_prefix()}{version_id}"

    def _version_status_key_prefix(self) -> str:
        value = self.config.get("dataset_versions.status_key_prefix")
        if not value:
            raise ValueError("Missing required configuration: dataset_versions.status_key_prefix")
        return str(value)

    def _persist_version(self, version: Dict[str, Any]) -> None:
        payload = json.dumps(version, ensure_ascii=False, indent=2)
        persister = getattr(self.db, "persist_dataset_version", None)
        if callable(persister):
            persister(deepcopy(version))

        self.db.set_system_status(self._version_status_key(version["version_id"]), payload)

        tmp_path = f"{version['version_path']}.tmp"
        with open(tmp_path, "w", encoding="utf-8") as version_file:
            version_file.write(payload)
        os.replace(tmp_path, version["version_path"])

    def _load_persisted_version(self, version_id: str) -> Optional[Dict[str, Any]]:
        getter = getattr(self.db, "get_dataset_version", None)
        if not callable(getter):
            return None
        return getter(version_id)

    def _list_persisted_versions(
        self,
        workspace_id: Optional[str],
    ) -> list[Dict[str, Any]]:
        lister = getattr(self.db, "list_dataset_versions", None)
        if not callable(lister):
            return []
        return lister(workspace_id=workspace_id)
