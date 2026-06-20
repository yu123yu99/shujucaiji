from __future__ import annotations

from collections import Counter
from copy import deepcopy
from typing import Any, Dict, Iterable

from src.assets.annotation_quality import AnnotationQualityService
from src.assets.catalog import AssetCatalogService


class AssetDatasetSnapshotService:
    """Build modality-neutral, annotation-complete dataset samples."""

    def __init__(self, config: Any, db: Any):
        self.config = config
        self.db = db
        self.catalog = AssetCatalogService(config, db)
        self.annotation_quality = AnnotationQualityService(config)

    def create_snapshot(
        self,
        *,
        include_legacy: bool = True,
        workspace_id: str | None = None,
    ) -> Dict[str, Any]:
        total_assets = 0
        annotated_assets = 0
        missing_file_assets = 0
        external_asset_count = 0
        modality_distribution: Counter[str] = Counter()
        annotation_type_distribution: Counter[str] = Counter()
        label_distribution: Counter[str] = Counter()
        samples: list[Dict[str, Any]] = []
        quality_evaluations: list[Dict[str, Any]] = []

        for asset in self._iter_assets(
            include_legacy=include_legacy,
            workspace_id=workspace_id,
        ):
            total_assets += 1
            annotations = self.catalog.get_annotations(
                str(asset["asset_id"]),
                latest_only=True,
            )
            if not annotations:
                continue

            annotated_assets += 1
            quality_evaluation = self.annotation_quality.evaluate_asset(
                asset,
                annotations,
            )
            quality_evaluations.append(quality_evaluation)
            if not quality_evaluation["valid"]:
                continue

            storage_state = str(asset.get("storage_state") or "unknown")
            if storage_state == "missing":
                missing_file_assets += 1
            elif storage_state == "external":
                external_asset_count += 1

            sample = self._build_sample(asset, annotations)
            samples.append(sample)
            modality_distribution.update([sample["modality"]])
            annotation_type_distribution.update(sample["annotation_types"])
            label_distribution.update(sample["labels"])

        annotation_quality = self.annotation_quality.summarize(
            quality_evaluations,
            total_assets=total_assets,
            workspace_id=workspace_id,
        )
        return {
            "samples": samples,
            "total_assets": total_assets,
            "annotated_assets": annotated_assets,
            "usable_assets": len(samples),
            "annotation_count": sum(
                int(sample.get("annotation_count") or 0)
                for sample in samples
            ),
            "missing_file_assets": missing_file_assets,
            "external_asset_count": external_asset_count,
            "modality_distribution": dict(sorted(modality_distribution.items())),
            "annotation_type_distribution": dict(
                sorted(annotation_type_distribution.items())
            ),
            "label_distribution": dict(sorted(label_distribution.items())),
            "annotation_quality": annotation_quality,
            "workspace_id": workspace_id,
        }

    def _iter_assets(
        self,
        *,
        include_legacy: bool,
        workspace_id: str | None,
    ) -> Iterable[Dict[str, Any]]:
        page_size = self._positive_int("assets.export_page_size")
        offset = 0
        while True:
            page = self.catalog.list_assets(
                include_legacy=include_legacy,
                limit=page_size,
                offset=offset,
                workspace_id=workspace_id,
            )
            items = page.get("items") or []
            yield from items
            offset += len(items)
            if not items or offset >= int(page.get("total") or 0):
                return

    def _build_sample(
        self,
        asset: Dict[str, Any],
        annotations: list[Dict[str, Any]],
    ) -> Dict[str, Any]:
        snapshot_annotations = [
            {
                key: deepcopy(value)
                for key, value in annotation.items()
                if key not in {"id", "asset_id"}
            }
            for annotation in annotations
        ]
        labels = sorted(
            {
                str(annotation.get("label")).strip()
                for annotation in snapshot_annotations
                if str(annotation.get("label") or "").strip()
            }
        )
        annotation_types = sorted(
            {
                str(annotation.get("annotation_type")).strip()
                for annotation in snapshot_annotations
                if str(annotation.get("annotation_type") or "").strip()
            }
        )
        return {
            "asset_id": asset.get("asset_id"),
            "name": asset.get("name") or "",
            "uri": asset.get("uri") or "",
            "modality": asset.get("modality") or "binary",
            "mime_type": asset.get("mime_type"),
            "status": asset.get("status"),
            "lifecycle_stage": asset.get("lifecycle_stage"),
            "source_type": asset.get("source_type"),
            "source_ref": asset.get("source_ref"),
            "parent_asset_id": asset.get("parent_asset_id"),
            "checksum": asset.get("checksum"),
            "size_bytes": asset.get("size_bytes"),
            "metadata": deepcopy(asset.get("metadata") or {}),
            "workspace_ids": list(asset.get("workspace_ids") or []),
            "storage_state": asset.get("storage_state"),
            "quality_flags": list(asset.get("quality_flags") or []),
            "created_at": asset.get("created_at"),
            "updated_at": asset.get("updated_at"),
            "legacy_ref": deepcopy(asset.get("legacy_ref")),
            "lineage": self._build_lineage(asset),
            "annotation_count": len(snapshot_annotations),
            "annotation_types": annotation_types,
            "labels": labels,
            "annotations": snapshot_annotations,
        }

    def _build_lineage(self, asset: Dict[str, Any]) -> Dict[str, Any]:
        metadata = asset.get("metadata") or {}
        processing = (
            deepcopy(metadata.get("processing"))
            if isinstance(metadata, dict) and isinstance(metadata.get("processing"), dict)
            else {}
        )
        return {
            "parent_asset_id": asset.get("parent_asset_id"),
            "derived_asset_ids": self._derived_asset_ids(asset.get("asset_id")),
            "source_type": asset.get("source_type"),
            "source_ref": asset.get("source_ref"),
            "processing": processing,
        }

    def _derived_asset_ids(self, asset_id: Any) -> list[str]:
        normalized = str(asset_id or "").strip()
        if not normalized:
            return []
        lister = getattr(self.db, "list_asset_children", None)
        if not callable(lister):
            return []
        return [
            str(child.get("asset_id"))
            for child in lister(normalized)
            if str(child.get("asset_id") or "").strip()
        ]

    def _positive_int(self, key: str) -> int:
        value = self.config.get(key)
        if value is None or int(value) <= 0:
            raise ValueError(f"Configuration '{key}' must be a positive integer.")
        return int(value)
