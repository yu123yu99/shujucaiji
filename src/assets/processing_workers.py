from __future__ import annotations

import json
from copy import deepcopy
from typing import Any, Dict, Optional

from src.assets.catalog import AssetConflictError, AssetNotFoundError, AssetValidationError


class ProcessingWorkerDirectoryService:
    """Coordinate worker presence, capability matching, and worker health summaries."""

    def __init__(self, config: Any, db: Any):
        self.config = config
        self.db = db

    def register_worker(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        worker_id = self._required_text(payload.get("worker_id"), "worker_id")
        operators = self._text_list(payload.get("operators"), "operators")
        modalities = self._text_list(payload.get("modalities") or [], "modalities")
        metadata = self._limited_mapping(payload.get("metadata") or {}, "Worker metadata")
        return self.db.register_asset_processing_worker(
            worker_id=worker_id,
            display_name=self._optional_text(payload.get("display_name")),
            operators=operators,
            modalities=modalities,
            metadata=metadata,
            offline_after_seconds=self._offline_after_seconds(),
        )

    def heartbeat_worker(
        self,
        worker_id: str,
        payload: Dict[str, Any],
    ) -> Dict[str, Any]:
        normalized_worker_id = self._required_text(worker_id, "worker_id")
        metadata = payload.get("metadata")
        if metadata is not None:
            metadata = self._limited_mapping(metadata, "Worker metadata")
        result = self.db.heartbeat_asset_processing_worker(
            worker_id=normalized_worker_id,
            active_job_id=self._optional_text(payload.get("active_job_id")),
            metadata=metadata,
            offline_after_seconds=self._offline_after_seconds(),
        )
        if result.get("error") == "worker_not_found":
            raise AssetNotFoundError(
                f"Processing worker '{normalized_worker_id}' was not registered."
            )
        return result["worker"]

    def list_workers(
        self,
        *,
        operator_name: Optional[str] = None,
        modality: Optional[str] = None,
        status: Optional[str] = None,
        limit: Optional[int] = None,
    ) -> Dict[str, Any]:
        normalized_status = self._optional_text(status)
        if normalized_status and normalized_status not in {"online", "offline"}:
            raise AssetValidationError(
                "Processing worker status must be 'online' or 'offline'."
            )
        resolved_limit = self._list_limit(limit)
        items = self.db.list_asset_processing_workers(
            limit=resolved_limit,
            offline_after_seconds=self._offline_after_seconds(),
            operator_name=self._optional_text(operator_name),
            modality=self._optional_text(modality),
            status=normalized_status,
        )
        online_count = sum(1 for item in items if item["status"] == "online")
        offline_count = sum(1 for item in items if item["status"] == "offline")
        return {
            "items": items,
            "count": len(items),
            "online_count": online_count,
            "offline_count": offline_count,
            "limit": resolved_limit,
            "require_registered_workers": self._require_registered_workers(),
            "offline_after_seconds": self._offline_after_seconds(),
        }

    def ensure_worker_can_claim(
        self,
        *,
        worker_id: str,
        operator_name: Optional[str],
    ) -> None:
        if not self._require_registered_workers():
            return
        if not operator_name:
            raise AssetValidationError(
                "Registered worker scheduling requires an operator_name."
            )
        worker = self.db.get_asset_processing_worker(
            worker_id,
            offline_after_seconds=self._offline_after_seconds(),
        )
        if not worker:
            raise AssetConflictError(
                f"Processing worker '{worker_id}' is not registered."
            )
        if worker["status"] != "online":
            raise AssetConflictError(
                f"Processing worker '{worker_id}' is offline."
            )
        if operator_name not in worker["operators"]:
            raise AssetConflictError(
                f"Processing worker '{worker_id}' lacks capability '{operator_name}'."
            )

    def mark_active(self, *, worker_id: str, active_job_id: Optional[str]) -> None:
        worker = self.db.get_asset_processing_worker(
            worker_id,
            offline_after_seconds=self._offline_after_seconds(),
        )
        if not worker:
            return
        self.db.heartbeat_asset_processing_worker(
            worker_id=worker_id,
            active_job_id=active_job_id,
            metadata=None,
            offline_after_seconds=self._offline_after_seconds(),
        )

    def _limited_mapping(self, value: Any, label: str) -> Dict[str, Any]:
        if not isinstance(value, dict):
            raise AssetValidationError(f"{label} must be a JSON object.")
        try:
            serialized = json.dumps(value, ensure_ascii=False, sort_keys=True)
        except (TypeError, ValueError) as exc:
            raise AssetValidationError(f"{label} must be JSON serializable.") from exc
        if len(serialized.encode("utf-8")) > self._max_metadata_bytes():
            raise AssetValidationError(f"{label} exceeds the configured size limit.")
        return deepcopy(value)

    def _text_list(self, value: Any, label: str) -> list[str]:
        if not isinstance(value, list):
            raise AssetValidationError(f"{label} must be a list.")
        normalized = [
            str(item).strip()
            for item in value
            if str(item).strip()
        ]
        if label == "operators" and not normalized:
            raise AssetValidationError("At least one operator capability is required.")
        return list(dict.fromkeys(normalized))

    def _offline_after_seconds(self) -> int:
        return int(
            self._required_config("assets.processing_workers.offline_after_seconds")
        )

    def _require_registered_workers(self) -> bool:
        return bool(
            self._required_config("assets.processing_workers.require_registered_workers")
        )

    def _max_metadata_bytes(self) -> int:
        return int(
            self._required_config("assets.processing_workers.max_metadata_bytes")
        )

    def _list_limit(self, value: Optional[int]) -> int:
        default_limit = int(
            self._required_config("assets.processing_workers.default_list_limit")
        )
        max_limit = int(
            self._required_config("assets.processing_workers.max_list_limit")
        )
        resolved = default_limit if value is None else int(value)
        if resolved <= 0 or resolved > max_limit:
            raise AssetValidationError(
                f"Processing worker list limit must be between 1 and {max_limit}."
            )
        return resolved

    def _required_config(self, key: str) -> Any:
        value = self.config.get(key)
        if value is None:
            raise RuntimeError(f"Missing required configuration: {key}")
        return value

    @staticmethod
    def _required_text(value: Any, label: str) -> str:
        text = str(value or "").strip()
        if not text:
            raise AssetValidationError(f"{label} is required.")
        return text

    @staticmethod
    def _optional_text(value: Any) -> Optional[str]:
        text = str(value).strip() if value is not None else ""
        return text or None
