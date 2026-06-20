#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
训练任务与数据集版本快照的绑定服务。

该模块负责把 dataset version 转换为训练入口可消费的轻量 lineage 摘要，
并把版本就绪状态并入训练预检报告。
"""
from __future__ import annotations

from copy import deepcopy
from typing import Any, Dict, Optional

from src.integration.dataset_version import DatasetVersionService


class TrainingDatasetVersionBinding:
    """解析并校验训练任务绑定的数据集版本。"""

    def __init__(self, config: Any, db: Any):
        self._version_service = DatasetVersionService(config, db)

    def resolve(self, dataset_version_id: Optional[str]) -> Optional[Dict[str, Any]]:
        if not dataset_version_id:
            return None

        version = self._version_service.get_version(dataset_version_id)
        if not version:
            raise ValueError("未找到指定数据集版本。")

        summary = version.get("summary") or {}
        readiness = version.get("readiness") or {}
        export_artifact = (version.get("artifacts") or {}).get("export") or {}
        blockers = list(readiness.get("blockers") or [])
        if not version.get("training_ready"):
            if not blockers:
                blockers.append("指定数据集版本尚未达到训练就绪状态。")

        return {
            "version_id": version.get("version_id") or dataset_version_id,
            "name": version.get("name") or "",
            "status": version.get("status") or "",
            "training_ready": bool(version.get("training_ready")),
            "sample_count": int(summary.get("sample_count") or 0),
            "export_format": summary.get("export_format") or export_artifact.get("format"),
            "export_path": export_artifact.get("path"),
            "source_task_id": version.get("source_task_id"),
            "version_path": version.get("version_path"),
            "blockers": blockers,
        }

    def merge_with_readiness(
        self,
        readiness_report: Dict[str, Any],
        dataset_version: Optional[Dict[str, Any]],
    ) -> Dict[str, Any]:
        merged = deepcopy(readiness_report)
        if not dataset_version:
            return merged

        merged["dataset_version"] = dataset_version
        if dataset_version["blockers"]:
            merged["ready"] = False
            merged.setdefault("blockers", [])
            merged["blockers"].extend(dataset_version["blockers"])
        return merged
