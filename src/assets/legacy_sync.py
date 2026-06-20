from __future__ import annotations

import hashlib
import json
import mimetypes
import os
from copy import deepcopy
from typing import Any, Dict, Optional


class LegacyAssetSyncService:
    """Register legacy image/video rows as first-class generic assets."""

    def __init__(self, config: Any, db: Any):
        self.config = config
        self.db = db

    def sync_image_record(
        self,
        *,
        image_id: Any,
        filename: Any,
        local_path: Any,
        status: Any = None,
        checksum: Any = None,
        asset_context: Optional[Dict[str, Any]] = None,
    ) -> Optional[Dict[str, Any]]:
        if not self._enabled():
            return None

        normalized_path = self._normalize_local_path(local_path)
        if image_id is None or not normalized_path:
            return None

        asset_id = self._legacy_asset_id(
            "assets.legacy_sync.image_asset_id_prefix",
            image_id,
        )
        legacy_status = self._optional_text(status)
        context = self._asset_context(asset_context)
        legacy_ref = {
            "kind": self._required_text("assets.legacy_sync.image_ref_kind"),
            "id": str(image_id),
        }
        metadata = deepcopy(context.get("metadata") or {})
        metadata["legacy_ref"] = legacy_ref
        metadata["legacy_status"] = legacy_status
        return self._create_asset(
            asset_id=asset_id,
            name=self._asset_name(filename, normalized_path, str(image_id)),
            uri=normalized_path,
            modality=self._required_text("assets.legacy_sync.image_modality"),
            status=self._optional_text(context.get("status"))
            or self._mapped_status(
                legacy_status,
                map_key="assets.legacy_sync.image_status_map",
                default_key="assets.legacy_sync.image_default_status",
            ),
            source_type=self._optional_text(context.get("source_type"))
            or self._required_text("assets.legacy_sync.source_type"),
            source_ref=self._optional_text(context.get("source_ref"))
            or str(image_id),
            checksum=self._optional_text(checksum),
            metadata=metadata,
            workspace_id=self._optional_text(context.get("workspace_id")),
        )

    def sync_video_task(
        self,
        *,
        task_id: Any,
        video_path: Any,
        status: Any = None,
        asset_context: Optional[Dict[str, Any]] = None,
    ) -> Optional[Dict[str, Any]]:
        if not self._enabled():
            return None

        normalized_path = self._normalize_local_path(video_path)
        task_ref = self._optional_text(task_id)
        if not task_ref or not normalized_path:
            return None

        asset_id = self._legacy_asset_id(
            "assets.legacy_sync.video_asset_id_prefix",
            task_ref,
        )
        legacy_status = self._optional_text(status)
        context = self._asset_context(asset_context)
        legacy_ref = {
            "kind": self._required_text("assets.legacy_sync.video_ref_kind"),
            "id": task_ref,
        }
        metadata = deepcopy(context.get("metadata") or {})
        metadata["legacy_ref"] = legacy_ref
        metadata["legacy_status"] = legacy_status
        return self._create_asset(
            asset_id=asset_id,
            name=self._asset_name(None, normalized_path, task_ref),
            uri=normalized_path,
            modality=self._required_text("assets.legacy_sync.video_modality"),
            status=self._optional_text(context.get("status"))
            or self._mapped_status(
                legacy_status,
                map_key="assets.legacy_sync.video_status_map",
                default_key="assets.legacy_sync.video_default_status",
            ),
            source_type=self._optional_text(context.get("source_type"))
            or self._required_text("assets.legacy_sync.source_type"),
            source_ref=self._optional_text(context.get("source_ref"))
            or task_ref,
            checksum=None,
            metadata=metadata,
            workspace_id=self._optional_text(context.get("workspace_id")),
        )

    def _create_asset(
        self,
        *,
        asset_id: str,
        name: str,
        uri: str,
        modality: str,
        status: str,
        source_type: str,
        source_ref: str,
        checksum: Optional[str],
        metadata: Dict[str, Any],
        workspace_id: Optional[str],
    ) -> Dict[str, Any]:
        payload = {
            "asset_id": asset_id,
            "name": name,
            "uri": uri,
            "uri_hash": hashlib.sha256(uri.encode("utf-8")).hexdigest(),
            "modality": modality,
            "mime_type": mimetypes.guess_type(uri)[0],
            "status": status,
            "source_type": source_type,
            "source_ref": source_ref,
            "parent_asset_id": None,
            "checksum": checksum,
            "size_bytes": self._file_size(uri),
            "metadata_json": self._serialize_metadata(metadata),
        }
        asset = self.db.create_asset(payload)
        if workspace_id:
            membership = self.db.add_asset_to_workspace(
                workspace_id=workspace_id,
                asset_id=asset["asset_id"],
                role=self._required_text(
                    "assets.workspaces.default_membership_role"
                ),
            )
            if not membership:
                raise ValueError(
                    f"Workspace '{workspace_id}' or asset "
                    f"'{asset['asset_id']}' was not found."
                )
            asset = self.db.get_asset(asset["asset_id"]) or asset
        return asset

    def _asset_context(
        self,
        value: Optional[Dict[str, Any]],
    ) -> Dict[str, Any]:
        if value is None:
            return {}
        if not isinstance(value, dict):
            raise TypeError("asset_context must be a dictionary.")
        return deepcopy(value)

    def _enabled(self) -> bool:
        return bool(self.config.get("assets.legacy_sync.enabled", False))

    def _legacy_asset_id(self, prefix_key: str, legacy_ref: Any) -> str:
        return f"{self._required_text(prefix_key)}{legacy_ref}"

    def _mapped_status(
        self,
        legacy_status: Optional[str],
        *,
        map_key: str,
        default_key: str,
    ) -> str:
        status_map = self.config.get(map_key)
        if not isinstance(status_map, dict):
            raise RuntimeError(f"Missing required configuration: {map_key}")

        normalized = str(legacy_status or "").strip().lower()
        default_status = self._required_text(default_key)
        return str(status_map.get(normalized) or default_status).strip().lower()

    def _serialize_metadata(self, metadata: Dict[str, Any]) -> str:
        payload = json.dumps(metadata, ensure_ascii=False)
        max_bytes = int(self.config.get("assets.max_metadata_bytes") or 0)
        if max_bytes and len(payload.encode("utf-8")) > max_bytes:
            raise ValueError("Legacy asset metadata exceeds configured size limit.")
        return payload

    def _required_text(self, key: str) -> str:
        value = self.config.get(key)
        text = str(value or "").strip()
        if not text:
            raise RuntimeError(f"Missing required configuration: {key}")
        return text

    def _optional_text(self, value: Any) -> Optional[str]:
        text = str(value).strip() if value is not None else ""
        return text or None

    def _asset_name(self, filename: Any, path: str, fallback: str) -> str:
        return self._optional_text(filename) or os.path.basename(path) or fallback

    def _normalize_local_path(self, path: Any) -> Optional[str]:
        text = self._optional_text(path)
        return os.path.abspath(text) if text else None

    def _file_size(self, path: str) -> Optional[int]:
        try:
            return os.path.getsize(path) if os.path.exists(path) else None
        except OSError:
            return None
