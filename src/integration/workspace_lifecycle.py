#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Workspace-level data lifecycle summary service."""
from __future__ import annotations

import os
from copy import deepcopy
from typing import Any, Dict

from src.assets.catalog import AssetCatalogService
from src.config.config_manager import ConfigManager
from src.db.db_manager import DBManager
from src.integration.dataset_version import DatasetVersionService
from src.integration.workflow_progress import WorkflowProgressBuilder
from src.integration.workflow_actions import WorkflowActionResolver


class WorkspaceLifecycleService:
    """Roll up collection, processing, annotation, export, and training readiness."""

    IMAGE_PROCESSING_STATUSES = {"processing", "queued", "running", "pending"}
    IMAGE_LABELED_STATUSES = {"labeled", "annotated", "reviewed", "completed"}
    VIDEO_ACTIVE_STATUSES = {"processing", "queued", "running", "pending"}

    def __init__(self, config_manager: ConfigManager, db_manager: DBManager):
        self.config = config_manager
        self.db = db_manager
        self.actions = WorkflowActionResolver(config_manager)

    def get_summary(
        self,
        *,
        storage_integrity: Dict[str, Any] | None = None,
    ) -> Dict[str, Any]:
        legacy_summary = (
            self.db.summarize_legacy_assets()
            if hasattr(self.db, "summarize_legacy_assets")
            else None
        )
        images = [] if legacy_summary is not None else self._load_images()
        video_tasks = [] if legacy_summary is not None else self._load_video_tasks()
        versions = DatasetVersionService(self.config, self.db).list_versions()
        catalog_summary = AssetCatalogService(self.config, self.db).get_summary(
            include_legacy=True,
            storage_integrity=storage_integrity,
        )

        asset_metrics = self._summarize_assets(
            images,
            video_tasks,
            catalog_summary,
            legacy_summary=legacy_summary,
        )
        version_metrics = self._summarize_dataset_versions(versions)
        stages = self._build_stages(asset_metrics, version_metrics)
        summary = self._build_summary(asset_metrics, version_metrics)
        next_actions = self._build_next_actions(asset_metrics, version_metrics)

        return {
            "summary": summary,
            "stages": stages,
            "workflow_progress": WorkflowProgressBuilder(self.config).build(
                stages=stages,
                next_actions=next_actions,
                ready_for_training_handoff=bool(summary.get("ready_for_training")),
            ),
            "next_actions": next_actions,
            "latest_dataset_version": self._compact_dataset_version(versions[0]) if versions else None,
        }

    def _load_images(self) -> list[Dict[str, Any]]:
        if not hasattr(self.db, "get_all_images"):
            return []
        try:
            images = self.db.get_all_images(include_missing=True)
        except TypeError:
            images = self.db.get_all_images()
        return self._normalize_records(images)

    def _load_video_tasks(self) -> list[Dict[str, Any]]:
        if not hasattr(self.db, "get_all_video_tasks"):
            return []
        return self._normalize_records(self.db.get_all_video_tasks())

    def _normalize_records(self, records: Any) -> list[Dict[str, Any]]:
        if not records:
            return []
        normalized = []
        for record in records:
            if isinstance(record, dict):
                normalized.append(deepcopy(record))
        return normalized

    def _summarize_assets(
        self,
        images: list[Dict[str, Any]],
        video_tasks: list[Dict[str, Any]],
        catalog_summary: Dict[str, Any],
        *,
        legacy_summary: Dict[str, Any] | None = None,
    ) -> Dict[str, Any]:
        if legacy_summary is None:
            image_count = len(images)
            video_task_count = len(video_tasks)
            labeled_image_count = sum(
                1
                for image in images
                if self._normalize_status(image.get("status"))
                in self.IMAGE_LABELED_STATUSES
            )
            processing_image_count = sum(
                1
                for image in images
                if self._normalize_status(image.get("status"))
                in self.IMAGE_PROCESSING_STATUSES
            )
            active_video_task_count = sum(
                1
                for task in video_tasks
                if self._normalize_status(task.get("status"))
                in self.VIDEO_ACTIVE_STATUSES
            )
        else:
            image_statuses = dict(
                legacy_summary.get("image_status_distribution") or {}
            )
            video_statuses = dict(
                legacy_summary.get("video_status_distribution") or {}
            )
            image_count = int(legacy_summary.get("image_count") or 0)
            video_task_count = int(legacy_summary.get("video_count") or 0)
            labeled_image_count = self._count_matching_statuses(
                image_statuses,
                self.IMAGE_LABELED_STATUSES,
            )
            processing_image_count = self._count_matching_statuses(
                image_statuses,
                self.IMAGE_PROCESSING_STATUSES,
            )
            active_video_task_count = self._count_matching_statuses(
                video_statuses,
                self.VIDEO_ACTIVE_STATUSES,
            )

        return {
            "image_count": image_count,
            "video_task_count": video_task_count,
            "total_assets": int(catalog_summary.get("total") or 0),
            "generic_asset_count": int(catalog_summary.get("generic_count") or 0),
            "legacy_asset_count": int(catalog_summary.get("legacy_count") or 0),
            "labeled_asset_count": int(catalog_summary.get("annotated_count") or 0),
            "modality_distribution": dict(
                catalog_summary.get("modality_distribution") or {}
            ),
            "asset_status_distribution": dict(
                catalog_summary.get("status_distribution") or {}
            ),
            "lifecycle_stage_distribution": dict(
                catalog_summary.get("lifecycle_stage_distribution") or {}
            ),
            "storage_state_distribution": dict(
                catalog_summary.get("storage_state_distribution") or {}
            ),
            "missing_file_count": int(catalog_summary.get("missing_file_count") or 0),
            "inaccessible_file_count": int(
                catalog_summary.get("inaccessible_file_count") or 0
            ),
            "file_backed_asset_count": int(
                catalog_summary.get("file_backed_asset_count") or 0
            ),
            "data_quality_status": str(
                catalog_summary.get("data_quality_status") or "empty"
            ),
            "storage_integrity": dict(
                catalog_summary.get("storage_integrity") or {}
            ),
            "labeled_image_count": labeled_image_count,
            "unlabeled_image_count": max(image_count - labeled_image_count, 0),
            "processing_image_count": processing_image_count,
            "active_video_task_count": active_video_task_count,
            "coverage_percent": self._percentage(labeled_image_count, image_count),
        }

    def _summarize_dataset_versions(self, versions: list[Dict[str, Any]]) -> Dict[str, int]:
        ready_count = 0
        existing_export_count = 0
        missing_export_count = 0

        for version in versions:
            if self._is_training_ready(version):
                ready_count += 1

            export_artifact = self._export_artifact(version)
            export_path = export_artifact.get("path")
            if export_path and os.path.exists(str(export_path)):
                existing_export_count += 1
            elif export_artifact:
                missing_export_count += 1

        return {
            "version_count": len(versions),
            "ready_count": ready_count,
            "blocked_count": max(len(versions) - ready_count, 0),
            "existing_export_count": existing_export_count,
            "missing_export_count": missing_export_count,
            "ready_training_input_count": ready_count,
        }

    def _build_stages(
        self,
        asset_metrics: Dict[str, Any],
        version_metrics: Dict[str, int],
    ) -> list[Dict[str, Any]]:
        return [
            {
                "key": "collection",
                "status": "ready" if asset_metrics["total_assets"] else "empty",
                "metrics": {
                    "image_count": asset_metrics["image_count"],
                    "video_task_count": asset_metrics["video_task_count"],
                    "total_assets": asset_metrics["total_assets"],
                    "generic_asset_count": asset_metrics["generic_asset_count"],
                    "legacy_asset_count": asset_metrics["legacy_asset_count"],
                    "modality_count": len(asset_metrics["modality_distribution"]),
                    "modality_distribution": asset_metrics["modality_distribution"],
                    "lifecycle_stage_distribution": asset_metrics[
                        "lifecycle_stage_distribution"
                    ],
                },
            },
            {
                "key": "data_quality",
                "status": self._data_quality_status(asset_metrics),
                "metrics": {
                    "missing_file_count": asset_metrics["missing_file_count"],
                    "inaccessible_file_count": asset_metrics[
                        "inaccessible_file_count"
                    ],
                    "file_backed_asset_count": asset_metrics["file_backed_asset_count"],
                    "storage_state_distribution": asset_metrics[
                        "storage_state_distribution"
                    ],
                    "scan_status": self._scan_status(asset_metrics),
                    "scan_progress_percent": self._scan_progress(asset_metrics),
                    "snapshot_stale": bool(
                        self._integrity_snapshot(asset_metrics).get("stale", True)
                    ),
                    "checked_at": self._integrity_snapshot(asset_metrics).get(
                        "checked_at"
                    ),
                    "refresh_scheduled": bool(
                        self._integrity_snapshot(asset_metrics).get(
                            "refresh_scheduled"
                        )
                    ),
                },
            },
            {
                "key": "processing",
                "status": self._processing_status(asset_metrics),
                "metrics": {
                    "processing_image_count": asset_metrics["processing_image_count"],
                    "active_video_task_count": asset_metrics["active_video_task_count"],
                },
            },
            {
                "key": "annotation",
                "status": self._annotation_status(asset_metrics),
                "metrics": {
                    "labeled_image_count": asset_metrics["labeled_image_count"],
                    "labeled_asset_count": asset_metrics["labeled_asset_count"],
                    "unlabeled_image_count": asset_metrics["unlabeled_image_count"],
                    "coverage_percent": asset_metrics["coverage_percent"],
                },
            },
            {
                "key": "dataset_versions",
                "status": self._dataset_version_status(version_metrics),
                "metrics": {
                    "version_count": version_metrics["version_count"],
                    "ready_count": version_metrics["ready_count"],
                    "blocked_count": version_metrics["blocked_count"],
                },
            },
            {
                "key": "exports",
                "status": self._export_status(version_metrics),
                "metrics": {
                    "existing_count": version_metrics["existing_export_count"],
                    "missing_count": version_metrics["missing_export_count"],
                },
            },
            {
                "key": "training_prep",
                "status": (
                    "ready"
                    if version_metrics["ready_training_input_count"]
                    and self._data_quality_status(asset_metrics) == "ready"
                    else "blocked"
                ),
                "metrics": {
                    "ready_training_input_count": version_metrics["ready_training_input_count"],
                },
            },
        ]

    def _build_summary(
        self,
        asset_metrics: Dict[str, Any],
        version_metrics: Dict[str, int],
    ) -> Dict[str, Any]:
        return {
            "total_assets": asset_metrics["total_assets"],
            "image_count": asset_metrics["image_count"],
            "video_task_count": asset_metrics["video_task_count"],
            "generic_asset_count": asset_metrics["generic_asset_count"],
            "legacy_asset_count": asset_metrics["legacy_asset_count"],
            "modality_distribution": asset_metrics["modality_distribution"],
            "lifecycle_stage_distribution": asset_metrics[
                "lifecycle_stage_distribution"
            ],
            "storage_state_distribution": asset_metrics[
                "storage_state_distribution"
            ],
            "missing_file_count": asset_metrics["missing_file_count"],
            "inaccessible_file_count": asset_metrics[
                "inaccessible_file_count"
            ],
            "file_backed_asset_count": asset_metrics["file_backed_asset_count"],
            "data_quality_status": self._data_quality_status(asset_metrics),
            "storage_integrity": self._integrity_snapshot(asset_metrics),
            "labeled_image_count": asset_metrics["labeled_image_count"],
            "labeled_asset_count": asset_metrics["labeled_asset_count"],
            "annotation_coverage_percent": asset_metrics["coverage_percent"],
            "dataset_version_count": version_metrics["version_count"],
            "ready_dataset_version_count": version_metrics["ready_count"],
            "existing_export_count": version_metrics["existing_export_count"],
            "ready_for_training": (
                version_metrics["ready_training_input_count"] > 0
                and self._data_quality_status(asset_metrics) == "ready"
            ),
        }

    def _build_next_actions(
        self,
        asset_metrics: Dict[str, Any],
        version_metrics: Dict[str, int],
    ) -> list[Dict[str, str]]:
        if asset_metrics["total_assets"] == 0:
            return [self._action("collect_data", "采集数据", "先导入、爬取或上传可用于处理和标注的数据。")]
        if (
            asset_metrics["missing_file_count"]
            + asset_metrics["inaccessible_file_count"]
            > 0
        ):
            return [
                self._action(
                    "repair_missing_files",
                    "修复存储问题",
                    "存在物理文件缺失或不可访问的资产，应先恢复文件、修正权限或清理失效记录，再进入后续处理和训练准备。",
                )
            ]
        if self._data_quality_status(asset_metrics) in {"active", "attention"} and (
            self._integrity_snapshot(asset_metrics).get("stale", True)
            or self._scan_status(asset_metrics) in {"not_scanned", "queued", "running"}
        ):
            return [
                self._action(
                    "scan_data_quality",
                    "扫描数据完整性",
                    "数据质量快照尚未生成或已经过期，请先完成存储完整性扫描。",
                )
            ]
        if asset_metrics["labeled_asset_count"] == 0:
            return [self._action("annotate_data", "补充标注", "当前资产尚未形成可训练样本，建议进入标注工作台。")]
        if version_metrics["ready_training_input_count"] == 0:
            return [self._action("create_dataset_version", "固化数据集版本", "将已标注资产导出并固化为可复用训练输入。")]
        return [self._ready_action()]

    def _processing_status(self, asset_metrics: Dict[str, Any]) -> str:
        if not asset_metrics["total_assets"]:
            return "empty"
        if (
            asset_metrics["processing_image_count"]
            or asset_metrics["active_video_task_count"]
            or asset_metrics["lifecycle_stage_distribution"].get("processing", 0) > 0
        ):
            return "active"
        return "ready"

    def _data_quality_status(self, asset_metrics: Dict[str, Any]) -> str:
        if not asset_metrics["total_assets"]:
            return "empty"
        scan_status = self._scan_status(asset_metrics)
        if scan_status in {"queued", "running"}:
            return "active"
        snapshot = self._integrity_snapshot(asset_metrics)
        if snapshot and snapshot.get("stale"):
            return "attention"
        if asset_metrics.get("data_quality_status") == "unknown":
            return "attention"
        if (
            asset_metrics["missing_file_count"]
            + asset_metrics["inaccessible_file_count"]
            > 0
        ):
            return "attention"
        return "ready"

    def _integrity_snapshot(self, asset_metrics: Dict[str, Any]) -> Dict[str, Any]:
        integrity = dict(asset_metrics.get("storage_integrity") or {})
        integrity["refresh_scheduled"] = bool(
            integrity.get("refresh_scheduled")
        )
        return integrity

    def _scan_status(self, asset_metrics: Dict[str, Any]) -> str:
        snapshot = self._integrity_snapshot(asset_metrics)
        active = snapshot.get("active_scan") or {}
        latest = snapshot.get("latest_scan") or {}
        return str(
            active.get("status")
            or latest.get("status")
            or snapshot.get("status")
            or "not_scanned"
        )

    def _scan_progress(self, asset_metrics: Dict[str, Any]) -> int:
        snapshot = self._integrity_snapshot(asset_metrics)
        active = snapshot.get("active_scan") or {}
        latest = snapshot.get("latest_scan") or {}
        if active:
            value = active.get("progress_percent")
        elif latest:
            value = latest.get("progress_percent")
        elif snapshot.get("status") == "completed":
            value = 100
        else:
            value = 0
        return self._safe_int(value, 0)

    def _annotation_status(self, asset_metrics: Dict[str, Any]) -> str:
        if not asset_metrics["total_assets"]:
            return "empty"
        if asset_metrics["labeled_asset_count"]:
            return "ready"
        return "attention"

    def _dataset_version_status(self, version_metrics: Dict[str, int]) -> str:
        if not version_metrics["version_count"]:
            return "empty"
        if version_metrics["ready_count"]:
            return "ready"
        return "attention"

    def _export_status(self, version_metrics: Dict[str, int]) -> str:
        if not version_metrics["version_count"]:
            return "empty"
        if version_metrics["existing_export_count"]:
            return "ready"
        return "attention"

    def _is_training_ready(self, version: Dict[str, Any]) -> bool:
        if version.get("training_ready") is not None:
            return bool(version.get("training_ready"))
        readiness = version.get("readiness") or {}
        return bool(readiness.get("training_ready"))

    def _compact_dataset_version(self, version: Dict[str, Any]) -> Dict[str, Any]:
        summary = version.get("summary") or {}
        readiness = version.get("readiness") or {}
        return {
            "version_id": version.get("version_id"),
            "name": version.get("name") or "",
            "status": version.get("status") or "unknown",
            "training_ready": self._is_training_ready(version),
            "created_at": version.get("created_at"),
            "updated_at": version.get("updated_at"),
            "sample_count": self._safe_int(
                summary.get("sample_count"),
                self._safe_int(readiness.get("sample_count"), 0),
            ),
            "export_format": summary.get("export_format") or self._export_artifact(version).get("format"),
        }

    def _export_artifact(self, version: Dict[str, Any]) -> Dict[str, Any]:
        artifact = (version.get("artifacts") or {}).get("export") or {}
        return deepcopy(artifact) if isinstance(artifact, dict) else {}

    def _normalize_status(self, status: Any) -> str:
        return str(status or "").strip().lower()

    def _count_matching_statuses(
        self,
        distribution: Dict[str, Any],
        accepted_statuses: set[str],
    ) -> int:
        return sum(
            int(count or 0)
            for status, count in distribution.items()
            if self._normalize_status(status) in accepted_statuses
        )

    def _percentage(self, numerator: int, denominator: int) -> int:
        if denominator <= 0:
            return 0
        return int(round((numerator / denominator) * 100))

    def _safe_int(self, value: Any, default: int) -> int:
        try:
            return int(value)
        except (TypeError, ValueError):
            return default

    def _ready_action(self) -> Dict[str, str]:
        return self._action(
            self._required_text("training_preparation.ready_action.key"),
            self._required_text("training_preparation.ready_action.label"),
            self._required_text("training_preparation.ready_action.description"),
        )

    def _required_text(self, key: str) -> str:
        value = self.config.get(key)
        if value is None or not str(value).strip():
            raise ValueError(f"Missing required configuration: {key}")
        return str(value).strip()

    def _action(self, key: str, label: str, description: str) -> Dict[str, str]:
        return self.actions.build(key, label, description)
