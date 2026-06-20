#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
流水线运行清单记录器。

该模块只负责把一次“采集 -> 处理 -> 标注 -> 导出”运行固化为结构化清单，
便于后续训练准备、审计追踪和前端复盘。
"""
from __future__ import annotations

import json
import os
from copy import deepcopy
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional, Tuple

from src.config.config_manager import ConfigManager
from src.db.db_manager import DBManager


class PipelineManifestRecorder:
    """记录并持久化单次流水线运行的结构化清单。"""

    def __init__(
        self,
        config_manager: ConfigManager,
        db_manager: DBManager,
        task_id: str,
        url: str,
        media_type: str,
        max_count: Optional[int],
        pipeline_configs: Optional[List[Dict[str, Any]]],
        prelabel_configs: Optional[Dict[str, Any]],
        export_format: Optional[str],
    ):
        self.config = config_manager
        self.db = db_manager
        self.task_id = task_id
        self.status_key = f"pipeline_manifest_{task_id}"
        self.manifest_path = self._resolve_manifest_path(task_id)
        created_at = self._now()
        self.manifest: Dict[str, Any] = {
            "task_id": task_id,
            "status": "processing",
            "created_at": created_at,
            "updated_at": created_at,
            "source": {
                "url": url,
                "media_type": media_type,
            },
            "request": {
                "max_count": max_count,
                "pipeline_configs": deepcopy(pipeline_configs or []),
                "prelabel": self._summarize_prelabel(prelabel_configs),
                "export_format": export_format,
            },
            "stages": [],
            "samples": [],
            "artifacts": {
                "raw_assets": [],
                "export": {},
            },
            "summary": {
                "saved_count": 0,
                "prelabel_count": 0,
                "export_format": export_format,
            },
        }
        if self.manifest_path:
            self.manifest["manifest_path"] = self.manifest_path
        self.persist()

    def _now(self) -> str:
        return datetime.now(timezone.utc).isoformat()

    def _resolve_manifest_path(self, task_id: str) -> Optional[str]:
        manifest_dir = self.config.get("storage.pipeline_manifest_dir")
        if not manifest_dir:
            return None
        safe_task_id = os.path.basename(str(task_id))
        os.makedirs(manifest_dir, exist_ok=True)
        return os.path.join(manifest_dir, f"{safe_task_id}.json")

    def _summarize_prelabel(self, prelabel_configs: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        if not prelabel_configs:
            return {}

        allowed_fields = (
            "task_type",
            "provider",
            "model",
            "confidence",
            "confidence_threshold",
        )
        summary = {
            key: prelabel_configs[key]
            for key in allowed_fields
            if key in prelabel_configs
        }
        summary["has_prompt"] = bool(prelabel_configs.get("prompt"))
        summary["has_question"] = bool(prelabel_configs.get("question"))
        return summary

    def record_stage(
        self,
        name: str,
        status: str,
        progress: int,
        message: str,
        extra: Optional[Dict[str, Any]] = None,
    ) -> None:
        stage = {
            "name": name,
            "status": status,
            "progress": progress,
            "message": message,
            "timestamp": self._now(),
        }
        if extra:
            stage["extra"] = deepcopy(extra)
        self.manifest["stages"].append(stage)
        self.manifest["updated_at"] = stage["timestamp"]
        self.persist()

    def record_raw_assets(self, paths: Iterable[str], media_type: str) -> None:
        raw_assets = self.manifest["artifacts"]["raw_assets"]
        for path in paths:
            raw_assets.append({
                "media_type": media_type,
                "path": path,
            })
        self.manifest["updated_at"] = self._now()
        self.persist()

    def record_samples(self, pairs: Iterable[Tuple[int, str]], status: str) -> None:
        self.manifest["samples"] = [
            {
                "image_id": image_id,
                "local_path": path,
                "status": status,
            }
            for image_id, path in pairs
        ]
        self.manifest["summary"]["saved_count"] = len(self.manifest["samples"])
        self.manifest["updated_at"] = self._now()
        self.persist()

    def mark_sample_labeled(self, image_id: int, annotations_count: int) -> None:
        for sample in self.manifest["samples"]:
            if sample["image_id"] == image_id:
                sample["status"] = "labeled"
                sample["annotations_count"] = annotations_count
                break
        self.manifest["summary"]["prelabel_count"] += annotations_count
        self.manifest["updated_at"] = self._now()
        self.persist()

    def record_export(self, format_type: str, path: str, download_url: Optional[str]) -> None:
        self.manifest["artifacts"]["export"] = {
            "format": format_type,
            "path": path,
            "download_url": download_url,
        }
        self.record_stage(
            name="export",
            status="completed",
            progress=95,
            message=f"{format_type.upper()} dataset export completed.",
            extra={"zip_path": path, "download_url": download_url},
        )

    def complete(self, summary: Dict[str, Any]) -> None:
        self.manifest["status"] = "completed"
        self.manifest["summary"].update(deepcopy(summary))
        self.manifest["updated_at"] = self._now()
        self.persist()

    def fail(self, detail: str) -> None:
        self.manifest["status"] = "failed"
        self.manifest["summary"]["error"] = detail
        self.manifest["updated_at"] = self._now()
        self.persist()

    def persist(self) -> None:
        payload = json.dumps(self.manifest, ensure_ascii=False, indent=2)
        self.db.set_system_status(self.status_key, payload)
        if not self.manifest_path:
            return

        tmp_path = f"{self.manifest_path}.tmp"
        with open(tmp_path, "w", encoding="utf-8") as manifest_file:
            manifest_file.write(payload)
        os.replace(tmp_path, self.manifest_path)
