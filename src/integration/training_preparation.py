#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Generic training preparation summary service."""
from __future__ import annotations

import datetime
import hashlib
import json
import os
from copy import deepcopy
from typing import Any, Dict, Iterable, List

from sqlalchemy import func

from src.exporter.export_readiness import ExportReadinessService
from src.integration.dataset_version import DatasetVersionService
from src.integration.dataset_readiness import DatasetReadinessService
from src.integration.workflow_actions import WorkflowActionResolver


class TrainingPreparationSnapshotCoordinator:
    """Persist and reuse training preparation summaries for dashboard polling."""

    def __init__(self, config: Any, db: Any):
        self.config = config
        self.db = db
        self.service = TrainingPreparationService(config, db)

    def get_summary(self) -> Dict[str, Any]:
        if not self._snapshot_enabled():
            summary = self.service.get_summary()
            return self._with_snapshot(
                summary,
                cache_hit=False,
                trigger="direct",
                stale=False,
                stale_reasons=[],
                generated_at=None,
                source_revision=self._current_source_revision(),
            )

        source_revision = self._current_source_revision()
        stored = self._load_snapshot()
        stale, reasons = self._snapshot_staleness(stored, source_revision)
        if stored and not stale:
            return self._with_snapshot(
                stored["summary"],
                cache_hit=True,
                trigger="cache",
                stale=False,
                stale_reasons=[],
                generated_at=stored.get("generated_at"),
                source_revision=source_revision,
            )

        return self.refresh(
            trigger="auto",
            stale_reasons=reasons,
            source_revision=source_revision,
        )

    def refresh(
        self,
        *,
        trigger: str = "manual",
        stale_reasons: List[str] | None = None,
        source_revision: str | None = None,
    ) -> Dict[str, Any]:
        resolved_revision = source_revision or self._current_source_revision()
        summary = self.service.get_summary()
        generated_at = self._now()
        if self._snapshot_enabled():
            self.db.set_system_status(
                self._status_key(),
                json.dumps(
                    {
                        "generated_at": generated_at,
                        "source_revision": resolved_revision,
                        "summary": summary,
                    },
                    ensure_ascii=False,
                ),
            )
        return self._with_snapshot(
            summary,
            cache_hit=False,
            trigger=trigger,
            stale=False,
            stale_reasons=list(stale_reasons or []),
            generated_at=generated_at,
            source_revision=resolved_revision,
        )

    def _load_snapshot(self) -> Dict[str, Any] | None:
        raw_value = self.db.get_system_status(self._status_key())
        if not raw_value:
            return None
        try:
            payload = json.loads(raw_value)
        except (TypeError, json.JSONDecodeError):
            return {
                "generated_at": None,
                "summary": None,
                "invalid": True,
            }
        if not isinstance(payload, dict) or not isinstance(payload.get("summary"), dict):
            return {
                "generated_at": None,
                "summary": None,
                "invalid": True,
            }
        return payload

    def _snapshot_staleness(
        self,
        stored: Dict[str, Any] | None,
        current_source_revision: str,
    ) -> tuple[bool, List[str]]:
        if not stored:
            return True, ["not_cached"]
        if stored.get("invalid"):
            return True, ["invalid_cache"]

        if stored.get("source_revision") != current_source_revision:
            return True, ["source_changed"]

        generated_at = self._parse_datetime(stored.get("generated_at"))
        if generated_at is None:
            return True, ["missing_generated_at"]

        ttl_seconds = self._positive_float("training_preparation.snapshot.ttl_seconds")
        age_seconds = (self._utcnow() - generated_at).total_seconds()
        if age_seconds > ttl_seconds:
            return True, ["ttl_expired"]
        return False, []

    def _with_snapshot(
        self,
        summary: Dict[str, Any],
        *,
        cache_hit: bool,
        trigger: str,
        stale: bool,
        stale_reasons: List[str],
        generated_at: str | None,
        source_revision: str,
    ) -> Dict[str, Any]:
        payload = deepcopy(summary)
        payload["snapshot"] = {
            "enabled": self._snapshot_enabled(),
            "cache_hit": bool(cache_hit),
            "trigger": trigger,
            "stale": bool(stale),
            "stale_reasons": list(stale_reasons),
            "generated_at": generated_at,
            "source_revision": source_revision,
            "ttl_seconds": (
                self._positive_float("training_preparation.snapshot.ttl_seconds")
                if self._snapshot_enabled()
                else None
            ),
        }
        return payload

    def _current_source_revision(self) -> str:
        payload = {
            "config": self._config_revision(),
            "data": self._data_revision(),
        }
        serialized = json.dumps(
            payload,
            ensure_ascii=False,
            sort_keys=True,
            default=str,
        )
        return hashlib.sha256(serialized.encode("utf-8")).hexdigest()

    def _config_revision(self) -> Dict[str, Any]:
        return {
            "task_types": self._config_value("training_preparation.task_types"),
            "export_formats": self._config_value("training_preparation.export_formats"),
            "minimum_training_samples": self._config_value(
                "training_preparation.minimum_samples"
            ),
            "minimum_dataset_version_samples": self._config_value(
                "dataset_versions.training_ready_min_samples"
            ),
        }

    def _data_revision(self) -> Any:
        revision_getter = getattr(
            self.db,
            "get_training_preparation_source_revision",
            None,
        )
        if callable(revision_getter):
            return revision_getter()

        if hasattr(self.db, "session_scope"):
            return self._data_revision_from_models()

        return {"source": "unavailable"}

    def _data_revision_from_models(self) -> Dict[str, Any]:
        from src.db.models import (
            AnnotationModel,
            AssetAnnotationModel,
            AssetModel,
            ImageModel,
            LidarAnnotationModel,
            SystemStatusModel,
            VideoTaskModel,
        )

        with self.db.session_scope() as session:
            dataset_prefix = self._dataset_version_status_prefix()
            return {
                "images": self._model_revision(
                    session,
                    ImageModel,
                    ImageModel.id,
                    max_fields=[ImageModel.created_at],
                    distributions=[ImageModel.status],
                ),
                "annotations": self._model_revision(
                    session,
                    AnnotationModel,
                    AnnotationModel.id,
                    max_fields=[
                        AnnotationModel.updated_at,
                        AnnotationModel.version,
                    ],
                ),
                "lidar_annotations": self._model_revision(
                    session,
                    LidarAnnotationModel,
                    LidarAnnotationModel.id,
                    max_fields=[LidarAnnotationModel.updated_at],
                ),
                "generic_assets": self._model_revision(
                    session,
                    AssetModel,
                    AssetModel.asset_id,
                    max_fields=[AssetModel.updated_at],
                    distributions=[AssetModel.modality, AssetModel.status],
                ),
                "generic_asset_annotations": self._model_revision(
                    session,
                    AssetAnnotationModel,
                    AssetAnnotationModel.id,
                    max_fields=[
                        AssetAnnotationModel.updated_at,
                        AssetAnnotationModel.version,
                    ],
                ),
                "video_tasks": self._model_revision(
                    session,
                    VideoTaskModel,
                    VideoTaskModel.id,
                    max_fields=[VideoTaskModel.updated_at],
                    distributions=[VideoTaskModel.status],
                ),
                "dataset_versions": {
                    "rows": self._system_status_revision(
                        session,
                        SystemStatusModel,
                        dataset_prefix,
                    )
                },
            }

    def _model_revision(
        self,
        session: Any,
        model: Any,
        id_field: Any,
        *,
        max_fields: List[Any],
        distributions: List[Any] | None = None,
    ) -> Dict[str, Any]:
        aggregate_fields = [
            func.count(id_field),
            func.max(id_field),
            *(func.max(field) for field in max_fields),
        ]
        row = session.query(*aggregate_fields).one()
        values = list(row)
        revision = {
            "count": values[0] or 0,
            "max_id": values[1],
            "max_fields": [self._revision_value(value) for value in values[2:]],
        }
        for field in distributions or []:
            revision[f"{field.key}_distribution"] = self._distribution(
                session,
                model,
                id_field,
                field,
            )
        return revision

    def _system_status_revision(
        self,
        session: Any,
        model: Any,
        key_prefix: str,
    ) -> Dict[str, Any]:
        row = (
            session.query(
                func.count(model.key),
                func.max(model.key),
                func.max(model.updated_at),
            )
            .filter(model.key.like(f"{key_prefix}%"))
            .one()
        )
        return {
            "count": row[0] or 0,
            "max_key": row[1],
            "max_updated_at": self._revision_value(row[2]),
        }

    def _distribution(
        self,
        session: Any,
        model: Any,
        id_field: Any,
        field: Any,
    ) -> Dict[str, int]:
        rows = (
            session.query(field, func.count(id_field))
            .group_by(field)
            .all()
        )
        return {
            str(key or ""): int(count or 0)
            for key, count in sorted(rows, key=lambda item: str(item[0] or ""))
        }

    def _revision_value(self, value: Any) -> Any:
        if hasattr(value, "isoformat"):
            return value.isoformat()
        return value

    def _config_value(self, key: str) -> Any:
        value = self.config.get(key)
        if value is None:
            raise ValueError(f"Missing required configuration: {key}")
        return value

    def _dataset_version_status_prefix(self) -> str:
        value = self.config.get("dataset_versions.status_key_prefix")
        if not value:
            raise ValueError(
                "Missing required configuration: dataset_versions.status_key_prefix"
            )
        return str(value)

    def _snapshot_enabled(self) -> bool:
        return bool(self.config.get("training_preparation.snapshot.enabled", False))

    def _status_key(self) -> str:
        value = self.config.get("training_preparation.snapshot.status_key")
        if not value:
            raise ValueError("Missing required configuration: training_preparation.snapshot.status_key")
        return str(value)

    def _positive_float(self, key: str) -> float:
        value = self.config.get(key)
        if value is None or float(value) <= 0:
            raise ValueError(f"Configuration '{key}' must be positive.")
        return float(value)

    def _now(self) -> str:
        return self._utcnow().isoformat()

    def _utcnow(self) -> datetime.datetime:
        return datetime.datetime.now(datetime.timezone.utc)

    def _parse_datetime(self, value: Any) -> datetime.datetime | None:
        if not value:
            return None
        try:
            parsed = datetime.datetime.fromisoformat(str(value))
        except ValueError:
            return None
        if parsed.tzinfo is None:
            return parsed.replace(tzinfo=datetime.timezone.utc)
        return parsed.astimezone(datetime.timezone.utc)


class TrainingPreparationService:
    """Unify task readiness, export readiness, and reusable dataset versions."""

    def __init__(self, config: Any, db: Any):
        self.config = config
        self.db = db
        self.actions = WorkflowActionResolver(config)

    def get_summary(self) -> Dict[str, Any]:
        tasks = self._build_task_reports()
        export_formats = self._build_export_reports()
        dataset_versions = self._summarize_dataset_versions()
        generic_dataset_ready = self._generic_dataset_ready(export_formats)
        current_dataset_ready = self._current_dataset_ready(tasks, export_formats)
        status = self._resolve_status(
            tasks=tasks,
            dataset_versions=dataset_versions,
            current_dataset_ready=current_dataset_ready,
        )

        return {
            "status": status,
            "ready": status == "ready",
            "current_dataset_ready": current_dataset_ready,
            "generic_dataset_ready": generic_dataset_ready,
            "tasks": tasks,
            "export_formats": export_formats,
            "dataset_versions": dataset_versions,
            "recommended": self._build_recommendation(
                tasks,
                export_formats,
                dataset_versions,
            ),
            "next_actions": self._build_next_actions(
                tasks=tasks,
                export_formats=export_formats,
                dataset_versions=dataset_versions,
                current_dataset_ready=current_dataset_ready,
            ),
        }

    def _build_task_reports(self) -> List[Dict[str, Any]]:
        task_types = self._configured_list("training_preparation.task_types")
        readiness = DatasetReadinessService(self.config)
        reports = []
        for task_type in task_types:
            label_map = self._derive_label_map(task_type)
            report = deepcopy(readiness.evaluate(self.db, task_type, label_map))
            report["task_type"] = task_type
            report["derived_label_map"] = label_map
            reports.append(report)
        return reports

    def _build_export_reports(self) -> List[Dict[str, Any]]:
        formats = self._configured_list("training_preparation.export_formats")
        readiness = ExportReadinessService(self.config)
        reports = []
        for format_type in formats:
            try:
                report = deepcopy(readiness.evaluate(self.db, format_type))
            except ValueError as exc:
                report = {
                    "format": format_type,
                    "ready": False,
                    "usable_images": 0,
                    "annotation_count": 0,
                    "blockers": [str(exc)],
                    "warnings": [],
                }
            reports.append(report)
        return reports

    def _summarize_dataset_versions(self) -> Dict[str, Any]:
        versions = DatasetVersionService(self.config, self.db).list_versions()
        compact_versions = [self._compact_version(version) for version in versions]
        ready_versions = [
            version
            for version in compact_versions
            if version.get("training_ready")
        ]
        return {
            "total_count": len(compact_versions),
            "ready_count": len(ready_versions),
            "blocked_count": max(len(compact_versions) - len(ready_versions), 0),
            "latest": compact_versions[0] if compact_versions else None,
            "latest_ready": ready_versions[0] if ready_versions else None,
            "items": compact_versions,
        }

    def _derive_label_map(self, task_type: str) -> Dict[str, int]:
        getter = getattr(self.db, "get_labeled_dataset", None)
        if not getter:
            return {}

        rows = getter(task_type) or []
        labels = sorted(
            {
                str(row.get("label")).strip()
                for row in self._iter_dicts(rows)
                if str(row.get("label") or "").strip()
            }
        )
        return {label: idx for idx, label in enumerate(labels)}

    def _compact_version(self, version: Dict[str, Any]) -> Dict[str, Any]:
        summary = version.get("summary") or {}
        readiness = version.get("readiness") or {}
        export_artifact = (version.get("artifacts") or {}).get("export") or {}
        export_path = export_artifact.get("path")
        return {
            "version_id": version.get("version_id"),
            "name": version.get("name") or "",
            "workspace_id": version.get("workspace_id"),
            "status": version.get("status") or "unknown",
            "training_ready": self._is_training_ready(version),
            "created_at": version.get("created_at"),
            "updated_at": version.get("updated_at"),
            "sample_count": self._safe_int(
                summary.get("sample_count"),
                self._safe_int(readiness.get("sample_count"), 0),
            ),
            "export_format": summary.get("export_format") or export_artifact.get("format"),
            "export_path": export_path,
            "export_exists": bool(export_path and os.path.exists(str(export_path))),
            "blockers": list(readiness.get("blockers") or []),
        }

    def _build_recommendation(
        self,
        tasks: List[Dict[str, Any]],
        export_formats: List[Dict[str, Any]],
        dataset_versions: Dict[str, Any],
    ) -> Dict[str, Any]:
        ready_task = self._first_ready(tasks)
        task = ready_task or self._highest_sample_task(tasks)
        export_format = self._recommended_export_format(
            export_formats,
            has_ready_task=bool(ready_task),
        )
        version = dataset_versions.get("latest_ready") or dataset_versions.get("latest")

        return {
            "task_type": (task or {}).get("task_type"),
            "export_format": (export_format or {}).get("format"),
            "dataset_version_id": (version or {}).get("version_id"),
            "dataset_version_name": (version or {}).get("name"),
        }

    def _recommended_export_format(
        self,
        export_formats: List[Dict[str, Any]],
        *,
        has_ready_task: bool,
    ) -> Dict[str, Any] | None:
        ready_formats = [
            report
            for report in export_formats
            if report.get("ready")
        ]
        preferred_format = next(
            (
                report
                for report in ready_formats
                if (
                    report.get("format") != "manifest"
                    if has_ready_task
                    else report.get("format") == "manifest"
                )
            ),
            None,
        )
        return preferred_format or (
            ready_formats[0]
            if ready_formats
            else (export_formats[0] if export_formats else None)
        )

    def _build_next_actions(
        self,
        *,
        tasks: List[Dict[str, Any]],
        export_formats: List[Dict[str, Any]],
        dataset_versions: Dict[str, Any],
        current_dataset_ready: bool,
    ) -> List[Dict[str, str]]:
        if dataset_versions.get("ready_count", 0) > 0:
            return [self._ready_action()]

        if current_dataset_ready:
            return [
                self._action(
                    "create_dataset_version",
                    "固化数据集版本",
                    "当前标注库已经满足任务与导出预检，建议先保存为可追溯的数据集版本。",
                )
            ]

        if not self._first_ready(tasks):
            return [
                self._action(
                    "annotate_data",
                    "补充训练样本",
                    "当前数据还没有满足任一训练任务的样本、标签映射或几何格式要求。",
                )
            ]

        if not self._first_ready(export_formats):
            return [
                self._action(
                    "fix_export_readiness",
                    "修复导出预检",
                    "已有可训练样本，但尚未满足任何配置导出格式的打包要求。",
                )
            ]

        return [
            self._action(
                "review_training_preparation",
                "复核训练准备",
                "训练准备摘要存在未覆盖的阻塞项，请查看任务、导出与数据集版本明细。",
            )
        ]

    def _resolve_status(
        self,
        *,
        tasks: List[Dict[str, Any]],
        dataset_versions: Dict[str, Any],
        current_dataset_ready: bool,
    ) -> str:
        if dataset_versions.get("ready_count", 0) > 0:
            return "ready"
        if current_dataset_ready:
            return "attention"
        if dataset_versions.get("total_count", 0) == 0 and not any(
            self._safe_int(task.get("annotation_count"), 0) for task in tasks
        ):
            return "empty"
        return "blocked"

    def _current_dataset_ready(
        self,
        tasks: List[Dict[str, Any]],
        export_formats: List[Dict[str, Any]],
    ) -> bool:
        return bool(
            (self._first_ready(tasks) and self._first_ready(export_formats))
            or self._generic_dataset_ready(export_formats)
        )

    def _generic_dataset_ready(
        self,
        export_formats: List[Dict[str, Any]],
    ) -> bool:
        return any(
            report.get("format") == "manifest" and report.get("ready")
            for report in export_formats
        )

    def _configured_list(self, key: str) -> List[str]:
        value = self.config.get(key)
        if value is None:
            raise ValueError(f"Missing required configuration: {key}")
        if isinstance(value, str):
            items = [item.strip() for item in value.split(",")]
        else:
            items = [str(item).strip() for item in value]
        return [item for item in items if item]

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

    def _iter_dicts(self, rows: Iterable[Any]) -> Iterable[Dict[str, Any]]:
        for row in rows:
            if isinstance(row, dict):
                yield row

    def _first_ready(self, reports: List[Dict[str, Any]]) -> Dict[str, Any] | None:
        for report in reports:
            if report.get("ready"):
                return report
        return None

    def _highest_sample_task(self, tasks: List[Dict[str, Any]]) -> Dict[str, Any] | None:
        if not tasks:
            return None
        task = max(
            tasks,
            key=lambda task: (
                self._safe_int(task.get("usable_samples"), 0),
                self._safe_int(task.get("annotation_count"), 0),
            ),
        )
        if not (
            self._safe_int(task.get("usable_samples"), 0)
            or self._safe_int(task.get("annotation_count"), 0)
        ):
            return None
        return task

    def _is_training_ready(self, version: Dict[str, Any]) -> bool:
        if version.get("training_ready") is not None:
            return bool(version.get("training_ready"))
        return bool((version.get("readiness") or {}).get("training_ready"))

    def _safe_int(self, value: Any, default: int) -> int:
        try:
            return int(value)
        except (TypeError, ValueError):
            return default

    def _action(self, key: str, label: str, description: str) -> Dict[str, str]:
        return self.actions.build(key, label, description)
