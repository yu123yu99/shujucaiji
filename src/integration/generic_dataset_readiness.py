from __future__ import annotations

from typing import Any, Dict, Optional

from src.exporter.export_readiness import ExportReadinessService


class GenericDatasetReadinessService:
    """Adapt modality-neutral Manifest readiness to the training handoff contract."""

    def __init__(self, config: Any):
        self.config = config

    def evaluate(
        self,
        db: Any,
        *,
        workspace_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        manifest = ExportReadinessService(self.config).evaluate(
            db,
            "manifest",
            workspace_id=workspace_id,
        )
        minimum_samples = self._minimum_annotated_assets()
        usable_samples = int(manifest.get("usable_assets") or 0)
        annotation_quality = dict(manifest.get("annotation_quality") or {})
        invalid_annotation_count = int(
            annotation_quality.get("invalid_annotation_count") or 0
        )
        blockers = []
        if usable_samples == 0:
            blockers.append("当前范围没有已标注的通用资产")
        if usable_samples < minimum_samples:
            blockers.append(
                f"至少需要 {minimum_samples} 个已标注资产，当前仅有 {usable_samples} 个"
            )
        if invalid_annotation_count and usable_samples == 0:
            blockers.append(
                "标注质量检查已阻止全部已标注资产进入训练准备"
            )

        return {
            "task_type": "generic",
            "workspace_id": workspace_id,
            "ready": not blockers,
            "export_format": "manifest",
            "minimum_samples": minimum_samples,
            "total_assets": int(manifest.get("total_assets") or 0),
            "annotated_assets": int(manifest.get("annotated_assets") or 0),
            "usable_samples": usable_samples,
            "annotation_count": int(manifest.get("annotation_count") or 0),
            "invalid_annotation_count": invalid_annotation_count,
            "annotation_quality": annotation_quality,
            "missing_file_assets": int(manifest.get("missing_file_assets") or 0),
            "external_asset_count": int(manifest.get("external_asset_count") or 0),
            "modality_distribution": dict(
                manifest.get("modality_distribution") or {}
            ),
            "annotation_type_distribution": dict(
                manifest.get("annotation_type_distribution") or {}
            ),
            "class_distribution": dict(manifest.get("class_distribution") or {}),
            "class_count": int(manifest.get("class_count") or 0),
            "blockers": blockers,
            "warnings": list(manifest.get("warnings") or []),
        }

    def _minimum_annotated_assets(self) -> int:
        key = "training_preparation.generic.minimum_annotated_assets"
        value = self.config.get(key)
        if value is None or int(value) <= 0:
            raise ValueError(f"Configuration '{key}' must be a positive integer.")
        return int(value)
