from __future__ import annotations

import hashlib
import json
import mimetypes
import os
import uuid
from copy import deepcopy
from typing import Any, Dict, Optional

from src.assets.storage_quality import (
    merge_storage_quality_summaries,
    summarize_storage_quality,
    with_storage_quality,
)
from src.assets.storage_integrity import StorageIntegrityService


class AssetCatalogError(Exception):
    """Base exception for asset catalog domain failures."""


class AssetValidationError(AssetCatalogError):
    pass


class AssetNotFoundError(AssetCatalogError):
    pass


class AssetConflictError(AssetCatalogError):
    pass


class AssetCatalogService:
    """Expose one asset contract across generic and legacy platform records."""

    def __init__(self, config, db):
        self.config = config
        self.db = db

    def register_asset(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        modality = self._validate_modality(payload.get("modality"))
        status = self._validate_status(
            payload.get("status") or self._required_config("assets.default_status")
        )
        uri = str(payload.get("uri") or "").strip()
        name = str(payload.get("name") or "").strip()
        if not uri:
            raise AssetValidationError("Asset uri is required.")
        if not name:
            raise AssetValidationError("Asset name is required.")

        metadata_json = self._serialize_limited_json(
            payload.get("metadata") or {},
            "assets.max_metadata_bytes",
            "Asset metadata",
        )
        source_type = self._validate_source_type(
            payload.get("source_type")
            or self._required_config("assets.default_source_type")
        )
        parent_asset_id = self._optional_text(payload.get("parent_asset_id"))
        if parent_asset_id and not self.db.get_asset(parent_asset_id):
            raise AssetNotFoundError(
                f"Parent asset '{parent_asset_id}' was not found."
            )
        workspace_id = self._optional_text(payload.get("workspace_id"))
        if workspace_id and not self.db.get_asset_workspace(workspace_id):
            raise AssetNotFoundError(
                f"Workspace '{workspace_id}' was not found."
            )

        repository_payload = {
            "asset_id": f"asset_{uuid.uuid4().hex}",
            "name": name,
            "uri": uri,
            "uri_hash": hashlib.sha256(uri.encode("utf-8")).hexdigest(),
            "modality": modality,
            "mime_type": self._optional_text(payload.get("mime_type")),
            "status": status,
            "source_type": source_type,
            "source_ref": self._optional_text(payload.get("source_ref")),
            "parent_asset_id": parent_asset_id,
            "checksum": self._optional_text(payload.get("checksum")),
            "size_bytes": payload.get("size_bytes"),
            "metadata_json": metadata_json,
        }
        asset = self.db.create_asset(repository_payload)
        if workspace_id:
            self._add_asset_to_workspace(asset["asset_id"], workspace_id)
            asset = self.db.get_asset(asset["asset_id"])
        return self._with_lifecycle_stage(asset)

    def list_assets(
        self,
        *,
        modality: Optional[str] = None,
        status: Optional[str] = None,
        include_legacy: bool = True,
        limit: Optional[int] = None,
        offset: int = 0,
        workspace_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        normalized_modality = self._validate_modality(modality) if modality else None
        normalized_status = self._validate_status(status) if status else None
        normalized_workspace = self._validate_workspace_id(workspace_id)
        resolved_limit = self._resolve_limit(limit)
        if offset < 0:
            raise AssetValidationError("Asset list offset must be non-negative.")

        legacy_items = (
            self._load_legacy_assets()
            if include_legacy and not normalized_workspace
            else []
        )
        legacy_items = self._filter_items(
            legacy_items,
            modality=normalized_modality,
            status=normalized_status,
        )

        fetch_limit = offset + resolved_limit + len(legacy_items)
        generic_result = self.db.list_assets(
            modality=normalized_modality,
            status=normalized_status,
            limit=max(fetch_limit, resolved_limit),
            offset=0,
            workspace_id=normalized_workspace,
        )
        generic_items = [
            self._with_lifecycle_stage(item)
            for item in (generic_result.get("items") or [])
        ]
        items = generic_items + legacy_items
        items.sort(
            key=lambda item: (str(item.get("created_at") or ""), str(item.get("asset_id") or "")),
            reverse=True,
        )

        return {
            "items": items[offset:offset + resolved_limit],
            "total": int(generic_result.get("total") or 0) + len(legacy_items),
            "limit": resolved_limit,
            "offset": offset,
            "include_legacy": include_legacy,
            "workspace_id": normalized_workspace,
        }

    def get_asset(self, asset_id: str) -> Dict[str, Any]:
        asset = self._get_generic_asset(asset_id)
        if asset:
            return self._with_lifecycle_stage(asset)
        legacy = self._get_legacy_asset(asset_id)
        if legacy:
            return legacy
        raise AssetNotFoundError(f"Asset '{asset_id}' was not found.")

    def get_summary(
        self,
        *,
        include_legacy: bool = True,
        storage_integrity: Optional[Dict[str, Any]] = None,
        workspace_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        normalized_workspace = self._validate_workspace_id(workspace_id)
        if hasattr(self.db, "summarize_assets"):
            generic = (
                self.db.summarize_assets(workspace_id=normalized_workspace)
                if normalized_workspace
                else self.db.summarize_assets()
            )
        else:
            generic = {
                "total": 0,
                "modality_distribution": {},
                "status_distribution": {},
            }
        modality_distribution = dict(generic.get("modality_distribution") or {})
        status_distribution = dict(generic.get("status_distribution") or {})
        legacy_count = 0
        legacy_items: list[Dict[str, Any]] = []
        effective_include_legacy = include_legacy and not normalized_workspace
        if (
            effective_include_legacy
            and hasattr(self.db, "summarize_legacy_assets")
            and not self._legacy_sync_enabled()
        ):
            legacy_summary = self.db.summarize_legacy_assets()
            legacy_count = int(legacy_summary.get("image_count") or 0) + int(
                legacy_summary.get("video_count") or 0
            )
            if legacy_summary.get("image_count"):
                modality_distribution["image"] = (
                    modality_distribution.get("image", 0)
                    + int(legacy_summary["image_count"])
                )
            if legacy_summary.get("video_count"):
                modality_distribution["video"] = (
                    modality_distribution.get("video", 0)
                    + int(legacy_summary["video_count"])
                )
            for status, count in (
                legacy_summary.get("image_status_distribution") or {}
            ).items():
                normalized = self._legacy_image_status(status)
                status_distribution[normalized] = (
                    status_distribution.get(normalized, 0) + int(count)
                )
            for status, count in (
                legacy_summary.get("video_status_distribution") or {}
            ).items():
                normalized = self._legacy_video_status(status)
                status_distribution[normalized] = (
                    status_distribution.get(normalized, 0) + int(count)
                )
        else:
            legacy_items = self._load_legacy_assets() if effective_include_legacy else []
            legacy_count = len(legacy_items)
            for item in legacy_items:
                self._increment(modality_distribution, item.get("modality"))
                self._increment(status_distribution, item.get("status"))
        lifecycle_stage_distribution = self._lifecycle_stage_distribution(
            status_distribution
        )
        integrity_status = storage_integrity or self._storage_integrity_status(
            include_legacy=effective_include_legacy
        )
        snapshot = dict(integrity_status.get("snapshot") or {})
        if not snapshot:
            snapshot = merge_storage_quality_summaries(
                generic,
                summarize_storage_quality(legacy_items),
            )
            snapshot["stale"] = False

        generic_count = int(generic.get("total") or 0)
        annotation_complete_statuses = {
            str(item).strip().lower()
            for item in self._required_config("assets.annotation_complete_statuses")
        }
        return {
            "total": generic_count + legacy_count,
            "generic_count": generic_count,
            "legacy_count": legacy_count,
            "annotated_count": sum(
                int(count)
                for status, count in status_distribution.items()
                if str(status).strip().lower() in annotation_complete_statuses
            ),
            "modality_distribution": dict(sorted(modality_distribution.items())),
            "status_distribution": dict(sorted(status_distribution.items())),
            "lifecycle_stage_distribution": dict(
                sorted(lifecycle_stage_distribution.items())
            ),
            "storage_state_distribution": dict(
                snapshot.get("storage_state_distribution") or {}
            ),
            "missing_file_count": int(snapshot.get("missing_file_count") or 0),
            "inaccessible_file_count": int(
                snapshot.get("inaccessible_file_count") or 0
            ),
            "file_backed_asset_count": int(
                snapshot.get("file_backed_asset_count") or 0
            ),
            "data_quality_status": str(
                snapshot.get("data_quality_status") or "unknown"
            ),
            "storage_integrity": {
                **snapshot,
                "active_scan": integrity_status.get("active_scan"),
                "latest_scan": integrity_status.get("latest_scan"),
                "refresh_scheduled": bool(
                    integrity_status.get("refresh_scheduled")
                ),
            },
            "workspace_id": normalized_workspace,
        }

    def get_capabilities(self) -> Dict[str, Any]:
        upload_extensions = self._required_config(
            "storage.upload.allowed_extensions_by_modality"
        )
        return {
            "supported_modalities": list(
                self._required_config("assets.supported_modalities")
            ),
            "supported_source_types": list(
                self._required_config("assets.supported_source_types")
            ),
            "allowed_statuses": list(
                self._required_config("assets.allowed_statuses")
            ),
            "supported_lifecycle_stages": list(
                self._required_config("assets.supported_lifecycle_stages")
            ),
            "default_lifecycle_stage": str(
                self._required_config("assets.default_lifecycle_stage")
            ),
            "lifecycle_stage_by_status": dict(
                self._required_config("assets.lifecycle_stage_by_status")
            ),
            "default_source_type": str(
                self._required_config("assets.default_source_type")
            ),
            "default_status": str(self._required_config("assets.default_status")),
            "derived_default_status": str(
                self._required_config("assets.derived_default_status")
            ),
            "processing_source_type": str(
                self._required_config("assets.processing_source_type")
            ),
            "status_transitions": deepcopy(
                self._required_config("assets.status_transitions")
            ),
            "annotation_templates": self._annotation_templates(),
            "default_annotation_type_by_modality": dict(
                self.config.get("assets.default_annotation_type_by_modality") or {}
            ),
            "processing_jobs": {
                "queued_status": str(
                    self._required_config("assets.processing_jobs.queued_status")
                ),
                "running_status": str(
                    self._required_config("assets.processing_jobs.running_status")
                ),
                "completed_status": str(
                    self._required_config("assets.processing_jobs.completed_status")
                ),
                "failed_status": str(
                    self._required_config("assets.processing_jobs.failed_status")
                ),
                "min_priority": int(
                    self._required_config("assets.processing_jobs.min_priority")
                ),
                "max_priority": int(
                    self._required_config("assets.processing_jobs.max_priority")
                ),
                "default_priority": int(
                    self._required_config("assets.processing_jobs.default_priority")
                ),
                "default_max_attempts": int(
                    self._required_config(
                        "assets.processing_jobs.default_max_attempts"
                    )
                ),
                "min_max_attempts": int(
                    self._required_config("assets.processing_jobs.min_max_attempts")
                ),
                "max_max_attempts": int(
                    self._required_config("assets.processing_jobs.max_max_attempts")
                ),
                "default_lease_seconds": int(
                    self._required_config(
                        "assets.processing_jobs.default_lease_seconds"
                    )
                ),
                "min_lease_seconds": int(
                    self._required_config("assets.processing_jobs.min_lease_seconds")
                ),
                "max_lease_seconds": int(
                    self._required_config("assets.processing_jobs.max_lease_seconds")
                ),
                "batch_create_limit": int(
                    self._required_config(
                        "assets.processing_jobs.batch_create_limit"
                    )
                ),
            },
            "upload": {
                "auto_register": bool(
                    self._required_config(
                        "storage.upload.asset_catalog.auto_register"
                    )
                ),
                "source_type": str(
                    self._required_config(
                        "storage.upload.asset_catalog.source_type"
                    )
                ),
                "status": str(
                    self._required_config(
                        "storage.upload.asset_catalog.status"
                    )
                ),
                "allowed_extensions_by_modality": {
                    str(modality): [
                        str(extension)
                        for extension in (extensions or [])
                    ]
                    for modality, extensions in upload_extensions.items()
                },
                "max_total_size_bytes": int(
                    self._required_config(
                        "storage.upload.max_total_size_bytes"
                    )
                ),
            },
            "local_processing": self._local_processing_capabilities(),
            "annotation_quality": {
                "enabled": bool(
                    self._required_config("annotation_quality.generic.enabled")
                ),
                "batch_max_items": int(
                    self._required_config(
                        "annotation_quality.generic.batch_max_items"
                    )
                ),
            },
            "max_metadata_bytes": int(
                self._required_config("assets.max_metadata_bytes")
            ),
            "max_annotation_payload_bytes": int(
                self._required_config("assets.max_annotation_payload_bytes")
            ),
        }

    def transition_status(self, asset_id: str, target_status: Any) -> Dict[str, Any]:
        if self._is_legacy_asset_id(asset_id):
            raise AssetConflictError(
                "Legacy asset statuses remain writable through their existing workflow."
            )
        asset = self.get_asset(asset_id)
        current_status = self._validate_status(asset.get("status"))
        normalized_target = self._validate_status(target_status)
        if normalized_target == current_status:
            return asset

        transitions = self._required_config("assets.status_transitions")
        allowed_targets = {
            str(item).strip().lower()
            for item in (transitions or {}).get(current_status, [])
        }
        if normalized_target not in allowed_targets:
            raise AssetConflictError(
                f"Asset status transition '{current_status}' -> "
                f"'{normalized_target}' is not allowed."
            )

        updated = self.db.update_asset_status(asset_id, normalized_target)
        if not updated:
            raise AssetNotFoundError(f"Asset '{asset_id}' was not found.")
        return self._with_lifecycle_stage(updated)

    def register_derivation(
        self,
        parent_asset_id: str,
        payload: Dict[str, Any],
    ) -> Dict[str, Any]:
        if self._is_legacy_asset_id(parent_asset_id):
            raise AssetConflictError(
                "Legacy assets cannot be parents in the generic asset registry."
            )
        parent_asset = self.get_asset(parent_asset_id)
        parent_workspace_ids = list(parent_asset.get("workspace_ids") or [])
        requested_workspace_id = self._optional_text(payload.get("workspace_id"))
        if requested_workspace_id and requested_workspace_id not in parent_workspace_ids:
            if not self.db.get_asset_workspace(requested_workspace_id):
                raise AssetNotFoundError(
                    f"Workspace '{requested_workspace_id}' was not found."
                )
            parent_workspace_ids.append(requested_workspace_id)

        metadata = deepcopy(payload.get("metadata") or {})
        if "processing" in metadata:
            raise AssetValidationError(
                "Asset metadata key 'processing' is reserved for derivation lineage."
            )
        operation = payload.get("operation") or {}
        operation_name = str(operation.get("name") or "").strip()
        if not operation_name:
            raise AssetValidationError("Processing operation name is required.")
        processing_payload = {
            "name": operation_name,
            "version": self._optional_text(operation.get("version")),
            "parameters": deepcopy(operation.get("parameters") or {}),
            "metrics": deepcopy(operation.get("metrics") or {}),
        }
        metadata["processing"] = json.loads(
            self._serialize_limited_json(
                processing_payload,
                "assets.max_processing_payload_bytes",
                "Processing lineage payload",
            )
        )

        derived = self.register_asset({
            "name": payload.get("name"),
            "uri": payload.get("uri"),
            "modality": payload.get("modality"),
            "mime_type": payload.get("mime_type"),
            "status": self._required_config("assets.derived_default_status"),
            "source_type": self._required_config("assets.processing_source_type"),
            "source_ref": parent_asset_id,
            "parent_asset_id": parent_asset_id,
            "checksum": payload.get("checksum"),
            "size_bytes": payload.get("size_bytes"),
            "metadata": metadata,
            "workspace_id": requested_workspace_id
            or (parent_workspace_ids[0] if parent_workspace_ids else None),
        })
        if derived.get("parent_asset_id") != parent_asset_id:
            raise AssetConflictError(
                "Derived asset URI is already registered under another lineage."
            )
        for workspace_id in parent_workspace_ids:
            self._add_asset_to_workspace(derived["asset_id"], workspace_id)
        derived = self.db.get_asset(derived["asset_id"])
        return self._with_lifecycle_stage(derived)

    def get_lineage(self, asset_id: str) -> Dict[str, Any]:
        if self._is_legacy_asset_id(asset_id):
            raise AssetConflictError(
                "Legacy assets do not participate in generic parent-child lineage."
            )
        asset = self.get_asset(asset_id)
        max_depth = self._positive_int_config("assets.lineage_max_depth")

        ancestors = []
        visited = {asset_id}
        parent_id = asset.get("parent_asset_id")
        while parent_id and len(ancestors) < max_depth:
            if parent_id in visited:
                raise AssetConflictError("Asset lineage contains a cycle.")
            visited.add(parent_id)
            parent = self.db.get_asset(parent_id)
            if not parent:
                break
            ancestors.append(self._with_lifecycle_stage(parent))
            parent_id = parent.get("parent_asset_id")
        ancestors.reverse()

        descendants = []
        queue = [(asset_id, 0)]
        visited = {asset_id}
        while queue:
            current_id, depth = queue.pop(0)
            if depth >= max_depth:
                continue
            for child in self.db.list_asset_children(current_id):
                child_id = str(child.get("asset_id") or "")
                if not child_id or child_id in visited:
                    continue
                visited.add(child_id)
                descendants.append(self._with_lifecycle_stage(child))
                queue.append((child_id, depth + 1))

        return {
            "asset": asset,
            "ancestors": ancestors,
            "descendants": descendants,
        }

    def add_annotation(self, asset_id: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        if self._is_legacy_asset_id(asset_id):
            raise AssetConflictError(
                "Legacy assets remain writable through their existing annotation workflow."
            )
        asset = self.get_asset(asset_id)
        repository_payload = self._prepare_annotation_payload(asset, payload)
        annotation = self.db.add_asset_annotation(asset_id, repository_payload)
        if not annotation:
            raise AssetNotFoundError(f"Asset '{asset_id}' was not found.")
        return annotation

    def add_annotations_batch(
        self,
        items: list[Dict[str, Any]],
    ) -> Dict[str, Any]:
        max_items = int(
            self._required_config("annotation_quality.generic.batch_max_items")
        )
        if max_items <= 0:
            raise RuntimeError(
                "Configuration 'annotation_quality.generic.batch_max_items' "
                "must be a positive integer."
            )
        if not isinstance(items, list) or not items:
            raise AssetValidationError("Batch annotations require at least one item.")
        if len(items) > max_items:
            raise AssetValidationError(
                f"Batch annotations cannot exceed {max_items} items."
            )

        prepared_items: list[Dict[str, Any]] = []
        for item in items:
            asset_id = str(item.get("asset_id") or "").strip()
            if not asset_id:
                raise AssetValidationError("Batch annotation asset_id is required.")
            if self._is_legacy_asset_id(asset_id):
                raise AssetConflictError(
                    "Legacy assets remain writable through their existing annotation workflow."
                )
            asset = self.get_asset(asset_id)
            annotation_payload = item.get("annotation")
            if not isinstance(annotation_payload, dict):
                raise AssetValidationError(
                    "Batch annotation item must contain an annotation object."
                )
            prepared_items.append({
                "asset_id": asset_id,
                **self._prepare_annotation_payload(asset, annotation_payload),
            })

        result = self.db.add_asset_annotations_batch(prepared_items)
        missing_asset_ids = list(result.get("missing_asset_ids") or [])
        if missing_asset_ids:
            raise AssetNotFoundError(
                f"Asset '{missing_asset_ids[0]}' was not found."
            )
        annotations = list(result.get("annotations") or [])
        return {
            "status": "completed",
            "count": len(annotations),
            "annotations": annotations,
        }

    def _prepare_annotation_payload(
        self,
        asset: Dict[str, Any],
        payload: Dict[str, Any],
    ) -> Dict[str, Any]:
        annotation_type = str(payload.get("annotation_type") or "").strip()
        if not annotation_type:
            raise AssetValidationError("annotation_type is required.")
        self._validate_annotation_template_payload(
            asset,
            annotation_type,
            payload.get("payload") or {},
        )

        payload_json = self._serialize_limited_json(
            payload.get("payload") or {},
            "assets.max_annotation_payload_bytes",
            "Annotation payload",
        )
        return {
            "annotation_type": annotation_type,
            "label": self._optional_text(payload.get("label")),
            "payload_json": payload_json,
            "source": str(payload.get("source") or "human").strip(),
            "confidence": payload.get("confidence"),
            "asset_status": self._validate_status(
                self._required_config("assets.annotated_status")
            ),
        }

    def get_annotations(
        self,
        asset_id: str,
        *,
        annotation_type: Optional[str] = None,
        latest_only: bool = True,
    ) -> list[Dict[str, Any]]:
        generic_asset = self._get_generic_asset(asset_id)
        if asset_id.startswith("image:"):
            legacy_annotations = self._get_legacy_image_annotations(
                asset_id,
                annotation_type=annotation_type,
            )
            if not generic_asset:
                return legacy_annotations
            generic_annotations = self.db.get_asset_annotations(
                asset_id,
                annotation_type=annotation_type,
                latest_only=latest_only,
            )
            return generic_annotations + legacy_annotations
        if asset_id.startswith("video:"):
            if generic_asset:
                return self.db.get_asset_annotations(
                    asset_id,
                    annotation_type=annotation_type,
                    latest_only=latest_only,
                )
            self.get_asset(asset_id)
            return []

        self.get_asset(asset_id)
        return self.db.get_asset_annotations(
            asset_id,
            annotation_type=annotation_type,
            latest_only=latest_only,
        )

    def _load_legacy_assets(self) -> list[Dict[str, Any]]:
        items: list[Dict[str, Any]] = []
        if hasattr(self.db, "get_all_images"):
            try:
                images = self.db.get_all_images(include_missing=True)
            except TypeError:
                images = self.db.get_all_images()
            for image in images or []:
                normalized = self._normalize_legacy_image(image)
                if not self._is_legacy_asset_id(normalized["asset_id"]):
                    continue
                items.append(normalized)

        if hasattr(self.db, "get_all_video_tasks"):
            for task in self.db.get_all_video_tasks() or []:
                normalized = self._normalize_legacy_video(task)
                if not self._is_legacy_asset_id(normalized["asset_id"]):
                    continue
                items.append(normalized)
        return items

    def _get_legacy_asset(self, asset_id: str) -> Optional[Dict[str, Any]]:
        if asset_id.startswith("image:") and hasattr(self.db, "get_image_by_id"):
            try:
                image_id = int(asset_id.split(":", 1)[1])
            except ValueError:
                raise AssetValidationError("Invalid legacy image asset id.")
            image = self.db.get_image_by_id(image_id)
            return self._normalize_legacy_image(image) if image else None

        if asset_id.startswith("video:") and hasattr(self.db, "get_video_task_by_id"):
            task_id = asset_id.split(":", 1)[1]
            task = self.db.get_video_task_by_id(task_id)
            return self._normalize_legacy_video(task) if task else None
        return None

    def _normalize_legacy_image(self, image: Dict[str, Any]) -> Dict[str, Any]:
        image_id = str(image.get("id"))
        local_path = image.get("local_path") or ""
        legacy_status = str(image.get("status") or "unlabeled").lower()
        status = self._legacy_image_status(legacy_status)
        return self._with_lifecycle_stage(with_storage_quality({
            "asset_id": f"image:{image_id}",
            "name": image.get("filename") or os.path.basename(str(local_path)),
            "uri": local_path,
            "modality": self.config.get("assets.legacy_sync.image_modality", "image"),
            "mime_type": mimetypes.guess_type(str(local_path))[0],
            "status": status,
            "source_type": self.config.get("assets.legacy_sync.source_type", "legacy"),
            "source_ref": image_id,
            "parent_asset_id": None,
            "checksum": image.get("image_hash"),
            "size_bytes": self._file_size(local_path),
            "metadata": {
                "legacy_status": legacy_status,
                "file_available": image.get("file_available"),
                "legacy_ref": {
                    "kind": self.config.get(
                        "assets.legacy_sync.image_ref_kind",
                        "image",
                    ),
                    "id": image_id,
                },
            },
            "created_at": image.get("created_at"),
            "updated_at": image.get("created_at"),
            "legacy_ref": {
                "kind": self.config.get("assets.legacy_sync.image_ref_kind", "image"),
                "id": image_id,
            },
        }))

    def _normalize_legacy_video(self, task: Dict[str, Any]) -> Dict[str, Any]:
        task_id = str(task.get("task_id"))
        video_path = task.get("video_path") or ""
        legacy_status = str(task.get("status") or "processing").lower()
        status = self._legacy_video_status(legacy_status)
        return self._with_lifecycle_stage(with_storage_quality({
            "asset_id": f"video:{task_id}",
            "name": os.path.basename(str(video_path)) or task_id,
            "uri": video_path,
            "modality": self.config.get("assets.legacy_sync.video_modality", "video"),
            "mime_type": mimetypes.guess_type(str(video_path))[0],
            "status": status,
            "source_type": self.config.get("assets.legacy_sync.source_type", "legacy"),
            "source_ref": task_id,
            "parent_asset_id": None,
            "checksum": None,
            "size_bytes": self._file_size(video_path),
            "metadata": {
                "legacy_status": legacy_status,
                "progress": task.get("progress"),
                "processed_video_path": task.get("processed_video_path"),
                "legacy_ref": {
                    "kind": self.config.get(
                        "assets.legacy_sync.video_ref_kind",
                        "video_task",
                    ),
                    "id": task_id,
                },
            },
            "created_at": task.get("created_at"),
            "updated_at": task.get("updated_at"),
            "legacy_ref": {
                "kind": self.config.get("assets.legacy_sync.video_ref_kind", "video_task"),
                "id": task_id,
            },
        }))

    def _get_legacy_image_annotations(
        self,
        asset_id: str,
        *,
        annotation_type: Optional[str],
    ) -> list[Dict[str, Any]]:
        asset = self.get_asset(asset_id)
        image_id = int(asset["legacy_ref"]["id"])
        rows = self.db.get_annotations_for_image(image_id)
        results = []
        for row in rows:
            row_type = row.get("annotation_type")
            if annotation_type and row_type != annotation_type:
                continue
            results.append({
                "id": row.get("id"),
                "asset_id": asset_id,
                "annotation_type": row_type,
                "label": row.get("label"),
                "payload": {
                    "box": deepcopy(row.get("box")),
                    "polygon": deepcopy(row.get("polygon")),
                    "text": deepcopy(row.get("text_payload")),
                },
                "source": "ai" if row.get("is_ai_prelabeled") else "human",
                "confidence": row.get("confidence"),
                "version": row.get("version"),
                "created_at": None,
                "updated_at": None,
            })
        return results

    def _filter_items(
        self,
        items: list[Dict[str, Any]],
        *,
        modality: Optional[str],
        status: Optional[str],
    ) -> list[Dict[str, Any]]:
        return [
            item
            for item in items
            if (not modality or item.get("modality") == modality)
            and (not status or item.get("status") == status)
        ]

    def _validate_modality(self, modality: Any) -> str:
        normalized = str(modality or "").strip().lower()
        supported = self._required_config("assets.supported_modalities")
        allowed = {str(item).strip().lower() for item in supported}
        if normalized not in allowed:
            raise AssetValidationError(
                f"Unsupported asset modality '{normalized or 'empty'}'."
            )
        return normalized

    def _validate_status(self, status: Any) -> str:
        normalized = str(status or "").strip().lower()
        configured = self._required_config("assets.allowed_statuses")
        allowed = {str(item).strip().lower() for item in configured}
        if normalized not in allowed:
            raise AssetValidationError(
                f"Unsupported asset status '{normalized or 'empty'}'."
            )
        return normalized

    def _validate_source_type(self, source_type: Any) -> str:
        normalized = str(source_type or "").strip().lower()
        configured = self._required_config("assets.supported_source_types")
        allowed = {str(item).strip().lower() for item in configured}
        if normalized not in allowed:
            raise AssetValidationError(
                f"Unsupported asset source_type '{normalized or 'empty'}'."
            )
        return normalized

    def _validate_workspace_id(self, workspace_id: Optional[str]) -> Optional[str]:
        normalized = self._optional_text(workspace_id)
        if not normalized:
            return None
        if not self.db.get_asset_workspace(normalized):
            raise AssetNotFoundError(f"Workspace '{normalized}' was not found.")
        return normalized

    def _annotation_templates(self) -> list[Dict[str, Any]]:
        configured = self.config.get("assets.annotation_templates") or []
        if not isinstance(configured, list):
            raise RuntimeError("Configuration 'assets.annotation_templates' must be a list.")
        return [
            deepcopy(template)
            for template in configured
            if isinstance(template, dict)
            and str(template.get("annotation_type") or "").strip()
        ]

    def _local_processing_capabilities(self) -> Dict[str, Any]:
        enabled = bool(self.config.get("assets.local_processing.enabled", False))
        bindings = self.config.get("assets.local_processing.operator_bindings") or {}
        if not isinstance(bindings, dict):
            bindings = {}
        return {
            "enabled": enabled,
            "worker_id": str(self.config.get("assets.local_processing.worker_id") or ""),
            "operators": [
                str(name)
                for name in bindings.keys()
                if str(name).strip()
            ],
            "default_batch_limit": (
                int(self.config.get("assets.local_processing.default_batch_limit"))
                if self.config.get("assets.local_processing.default_batch_limit") is not None
                else None
            ),
            "max_batch_limit": (
                int(self.config.get("assets.local_processing.max_batch_limit"))
                if self.config.get("assets.local_processing.max_batch_limit") is not None
                else None
            ),
            "max_batch_run_seconds": (
                float(self.config.get("assets.local_processing.max_batch_run_seconds"))
                if self.config.get("assets.local_processing.max_batch_run_seconds") is not None
                else None
            ),
            "default_concurrency": (
                int(self.config.get("assets.local_processing.default_concurrency"))
                if self.config.get("assets.local_processing.default_concurrency") is not None
                else None
            ),
            "max_concurrency": (
                int(self.config.get("assets.local_processing.max_concurrency"))
                if self.config.get("assets.local_processing.max_concurrency") is not None
                else None
            ),
        }

    def _annotation_template_for(
        self,
        annotation_type: str,
    ) -> Optional[Dict[str, Any]]:
        normalized_type = annotation_type.strip().lower()
        for template in self._annotation_templates():
            if str(template.get("annotation_type") or "").strip().lower() == normalized_type:
                return template
        return None

    def _validate_annotation_template_payload(
        self,
        asset: Dict[str, Any],
        annotation_type: str,
        payload: Any,
    ) -> None:
        template = self._annotation_template_for(annotation_type)
        if not template:
            return
        modalities = {
            str(item).strip().lower()
            for item in (template.get("modalities") or [])
            if str(item).strip()
        }
        asset_modality = str(asset.get("modality") or "").strip().lower()
        if modalities and asset_modality not in modalities:
            raise AssetValidationError(
                f"Annotation type '{annotation_type}' is not enabled for modality '{asset_modality}'."
            )
        if not isinstance(payload, dict):
            raise AssetValidationError("Annotation payload must be a JSON object.")
        missing_fields = [
            str(field).strip()
            for field in (template.get("required_payload_fields") or [])
            if str(field).strip()
            and (
                str(field).strip() not in payload
                or payload.get(str(field).strip()) in (None, "")
            )
        ]
        if missing_fields:
            raise AssetValidationError(
                "Annotation payload missing required field(s): "
                + ", ".join(missing_fields)
            )

    def _add_asset_to_workspace(self, asset_id: str, workspace_id: str) -> None:
        membership = self.db.add_asset_to_workspace(
            workspace_id=workspace_id,
            asset_id=asset_id,
            role=str(
                self._required_config("assets.workspaces.default_membership_role")
            ).strip(),
        )
        if not membership:
            raise AssetNotFoundError(
                f"Workspace '{workspace_id}' or asset '{asset_id}' was not found."
            )

    def _resolve_limit(self, limit: Optional[int]) -> int:
        default_limit = int(self._required_config("assets.default_list_limit"))
        max_limit = int(self._required_config("assets.max_list_limit"))
        resolved = default_limit if limit is None else int(limit)
        if resolved <= 0 or resolved > max_limit:
            raise AssetValidationError(
                f"Asset list limit must be between 1 and {max_limit}."
            )
        return resolved

    def _serialize_limited_json(self, value: Any, config_key: str, label: str) -> str:
        try:
            serialized = json.dumps(value, ensure_ascii=False, sort_keys=True)
        except (TypeError, ValueError) as exc:
            raise AssetValidationError(f"{label} must be JSON serializable.") from exc
        max_bytes = int(self._required_config(config_key))
        if len(serialized.encode("utf-8")) > max_bytes:
            raise AssetValidationError(f"{label} exceeds the configured size limit.")
        return serialized

    def _required_config(self, key: str) -> Any:
        value = self.config.get(key)
        if value is None:
            raise RuntimeError(f"Missing required configuration: {key}")
        return value

    def _positive_int_config(self, key: str) -> int:
        value = self._required_config(key)
        if int(value) <= 0:
            raise RuntimeError(f"Configuration '{key}' must be a positive integer.")
        return int(value)

    def _optional_text(self, value: Any) -> Optional[str]:
        text = str(value).strip() if value is not None else ""
        return text or None

    def _file_size(self, path: Any) -> Optional[int]:
        try:
            return os.path.getsize(str(path)) if path and os.path.isfile(str(path)) else None
        except OSError:
            return None

    def _is_legacy_asset_id(self, asset_id: str) -> bool:
        if not (asset_id.startswith("image:") or asset_id.startswith("video:")):
            return False
        return self._get_generic_asset(asset_id) is None

    def _get_generic_asset(self, asset_id: str) -> Optional[Dict[str, Any]]:
        if not hasattr(self.db, "get_asset"):
            return None
        return self.db.get_asset(asset_id)

    def _increment(self, distribution: Dict[str, int], value: Any) -> None:
        key = str(value or "").strip()
        if key:
            distribution[key] = distribution.get(key, 0) + 1

    def _with_lifecycle_stage(self, asset: Dict[str, Any]) -> Dict[str, Any]:
        enriched = deepcopy(asset)
        enriched["lifecycle_stage"] = self._lifecycle_stage_for_status(
            enriched.get("status")
        )
        return enriched

    def _storage_integrity_status(self, *, include_legacy: bool) -> Dict[str, Any]:
        required = (
            "get_latest_completed_storage_integrity_scan",
            "get_storage_integrity_source_revision",
        )
        if (
            self.config.get("storage.integrity.sources")
            and all(hasattr(self.db, name) for name in required)
        ):
            return StorageIntegrityService(self.config, self.db).get_status(
                include_legacy=include_legacy
            )
        return {}

    def _legacy_image_status(self, status: Any) -> str:
        configured = self.config.get("assets.legacy_sync.image_status_map")
        default_status = self.config.get("assets.legacy_sync.image_default_status")
        normalized = str(status or "").strip().lower()
        if isinstance(configured, dict) and default_status:
            return str(configured.get(normalized) or default_status).strip().lower()
        return {
            "labeled": "labeled",
            "processing": "processing",
            "discarded": "archived",
        }.get(normalized, "ready")

    def _legacy_video_status(self, status: Any) -> str:
        configured = self.config.get("assets.legacy_sync.video_status_map")
        default_status = self.config.get("assets.legacy_sync.video_default_status")
        normalized = str(status or "").strip().lower()
        if isinstance(configured, dict) and default_status:
            return str(configured.get(normalized) or default_status).strip().lower()
        return {
            "completed": "ready",
            "failed": "failed",
            "processing": "processing",
        }.get(normalized, "collected")

    def _legacy_sync_enabled(self) -> bool:
        return bool(self.config.get("assets.legacy_sync.enabled", False))

    def _lifecycle_stage_distribution(
        self,
        status_distribution: Dict[str, Any],
    ) -> Dict[str, int]:
        distribution: Dict[str, int] = {}
        for status, count in status_distribution.items():
            stage = self._lifecycle_stage_for_status(status)
            distribution[stage] = distribution.get(stage, 0) + int(count or 0)
        return distribution

    def _lifecycle_stage_for_status(self, status: Any) -> str:
        normalized_status = str(status or "").strip().lower()
        mapping = self._required_config("assets.lifecycle_stage_by_status")
        stage = str(
            (mapping or {}).get(
                normalized_status,
                self._required_config("assets.default_lifecycle_stage"),
            )
        ).strip()
        supported = {
            str(item).strip()
            for item in self._required_config("assets.supported_lifecycle_stages")
        }
        default_stage = str(self._required_config("assets.default_lifecycle_stage")).strip()
        if stage not in supported:
            return default_stage
        return stage
