from __future__ import annotations

import json
import uuid
from typing import Any, Dict, Optional

from src.assets.catalog import AssetNotFoundError, AssetValidationError


class AssetWorkspaceService:
    """Manage top-level data workspaces for multi-project asset isolation."""

    def __init__(self, config, db):
        self.config = config
        self.db = db

    def create_workspace(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        name = str(payload.get("name") or "").strip()
        if not name:
            raise AssetValidationError("Workspace name is required.")

        status = self._validate_status(
            payload.get("status")
            or self._required_config("assets.workspaces.default_status")
        )
        metadata_json = self._serialize_limited_json(
            payload.get("metadata") or {},
            "assets.workspaces.max_metadata_bytes",
            "Workspace metadata",
        )
        return self.db.create_asset_workspace({
            "workspace_id": f"workspace_{uuid.uuid4().hex}",
            "name": name,
            "description": self._optional_text(payload.get("description")),
            "status": status,
            "metadata_json": metadata_json,
        })

    def get_workspace(self, workspace_id: str) -> Dict[str, Any]:
        normalized = self._normalize_workspace_id(workspace_id)
        workspace = self.db.get_asset_workspace(normalized)
        if not workspace:
            raise AssetNotFoundError(f"Workspace '{normalized}' was not found.")
        return workspace

    def list_workspaces(
        self,
        *,
        status: Optional[str] = None,
        limit: Optional[int] = None,
        offset: int = 0,
    ) -> Dict[str, Any]:
        if offset < 0:
            raise AssetValidationError("Workspace list offset must be non-negative.")
        resolved_limit = self._resolve_limit(limit)
        normalized_status = self._validate_status(status) if status else None
        result = self.db.list_asset_workspaces(
            status=normalized_status,
            limit=resolved_limit,
            offset=offset,
        )
        return {
            "items": result.get("items") or [],
            "total": int(result.get("total") or 0),
            "limit": resolved_limit,
            "offset": offset,
        }

    def ensure_workspace(self, workspace_id: Optional[str]) -> Optional[Dict[str, Any]]:
        if not workspace_id:
            return None
        return self.get_workspace(workspace_id)

    def membership_role(self) -> str:
        return str(
            self._required_config("assets.workspaces.default_membership_role")
        ).strip()

    def _normalize_workspace_id(self, value: Any) -> str:
        workspace_id = str(value or "").strip()
        if not workspace_id:
            raise AssetValidationError("Workspace id is required.")
        return workspace_id

    def _validate_status(self, value: Any) -> str:
        status = str(value or "").strip().lower()
        allowed = {
            str(item).strip().lower()
            for item in self._required_config("assets.workspaces.allowed_statuses")
        }
        if status not in allowed:
            raise AssetValidationError(f"Unsupported workspace status '{value}'.")
        return status

    def _resolve_limit(self, limit: Optional[int]) -> int:
        default_limit = int(
            self._required_config("assets.workspaces.default_list_limit")
        )
        max_limit = int(self._required_config("assets.workspaces.max_list_limit"))
        if limit is None:
            return default_limit
        return min(max(1, int(limit)), max_limit)

    def _serialize_limited_json(
        self,
        value: Any,
        limit_key: str,
        label: str,
    ) -> str:
        try:
            serialized = json.dumps(value, ensure_ascii=False, sort_keys=True)
        except (TypeError, ValueError) as exc:
            raise AssetValidationError(f"{label} must be JSON serializable.") from exc
        max_bytes = int(self._required_config(limit_key))
        if len(serialized.encode("utf-8")) > max_bytes:
            raise AssetValidationError(f"{label} exceeds configured size limit.")
        return serialized

    def _optional_text(self, value: Any) -> Optional[str]:
        if value is None:
            return None
        text = str(value).strip()
        return text or None

    def _required_config(self, key: str) -> Any:
        value = self.config.get(key)
        if value is None:
            raise AssetValidationError(f"Missing required config '{key}'.")
        return value
