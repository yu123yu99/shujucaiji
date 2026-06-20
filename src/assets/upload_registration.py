from __future__ import annotations

import mimetypes
import os
from copy import deepcopy
from typing import Any, Dict, Optional

from src.assets.catalog import (
    AssetCatalogService,
    AssetNotFoundError,
    AssetValidationError,
)


class UploadAssetRegistrationService:
    """Register verified local uploads as workspace-scoped generic assets."""

    def __init__(self, config: Any, db: Any):
        self.config = config
        self.db = db
        self.catalog = AssetCatalogService(config, db)

    def validate_workspace(self, workspace_id: Optional[str]) -> Optional[str]:
        normalized = self._optional_text(workspace_id)
        if normalized and not self.db.get_asset_workspace(normalized):
            raise AssetNotFoundError(
                f"Workspace '{normalized}' was not found."
            )
        return normalized

    def register(
        self,
        *,
        upload_id: str,
        filename: str,
        local_path: str,
        modality: str,
        fingerprint: str,
        workspace_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        normalized_modality = self._validate_modality(modality)
        normalized_workspace = self.validate_workspace(workspace_id)
        if not bool(
            self._required_config(
                "storage.upload.asset_catalog.auto_register"
            )
        ):
            return {
                "enabled": False,
                "asset": None,
                "image_id": None,
                "video_task_id": None,
                "workspace_id": normalized_workspace,
            }

        source_type = str(
            self._required_config(
                "storage.upload.asset_catalog.source_type"
            )
        ).strip()
        status = str(
            self._required_config(
                "storage.upload.asset_catalog.status"
            )
        ).strip()
        metadata = {
            "upload": {
                "upload_id": str(upload_id),
                "original_filename": str(filename),
                "modality": normalized_modality,
                "fingerprint": str(fingerprint),
            }
        }
        asset_context = {
            "source_type": source_type,
            "source_ref": str(upload_id),
            "status": status,
            "workspace_id": normalized_workspace,
            "metadata": deepcopy(metadata),
        }

        image_id = None
        video_task_id = None
        if normalized_modality == "image":
            image_result = self.db.add_image_with_asset(
                filename=filename,
                local_path=local_path,
                asset_context=asset_context,
            )
            image_id = image_result["image_id"]
            asset = image_result.get("asset")
        elif normalized_modality == "video":
            video_task_id = str(upload_id)
            video_result = self.db.add_video_task_with_asset(
                task_id=video_task_id,
                video_path=local_path,
                asset_context=asset_context,
            )
            self.db.update_video_task(
                video_task_id,
                "completed",
                100,
                "Video uploaded and verified via chunks.",
            )
            asset = video_result.get("asset")
        else:
            asset = self.catalog.register_asset(
                {
                    "name": filename,
                    "uri": local_path,
                    "modality": normalized_modality,
                    "mime_type": mimetypes.guess_type(local_path)[0],
                    "status": status,
                    "source_type": source_type,
                    "source_ref": str(upload_id),
                    "workspace_id": normalized_workspace,
                    "checksum": self._checksum(fingerprint),
                    "size_bytes": self._file_size(local_path),
                    "metadata": metadata,
                }
            )

        if not asset:
            raise AssetValidationError(
                "Uploaded file could not be registered in the asset catalog."
            )
        return {
            "enabled": True,
            "asset": asset,
            "image_id": image_id,
            "video_task_id": video_task_id,
            "workspace_id": normalized_workspace,
        }

    def _validate_modality(self, modality: Any) -> str:
        normalized = str(modality or "").strip().lower()
        supported = {
            str(item).strip().lower()
            for item in self._required_config("assets.supported_modalities")
        }
        upload_extensions = self._required_config(
            "storage.upload.allowed_extensions_by_modality"
        )
        if normalized not in supported or normalized not in upload_extensions:
            raise AssetValidationError(
                f"Unsupported upload modality '{normalized or 'empty'}'."
            )
        return normalized

    def _checksum(self, fingerprint: str) -> Optional[str]:
        normalized = str(fingerprint or "").strip()
        if "_" not in normalized and len(normalized) in {32, 64}:
            return normalized
        return None

    def _file_size(self, path: str) -> Optional[int]:
        try:
            return os.path.getsize(path)
        except OSError:
            return None

    def _required_config(self, key: str) -> Any:
        value = self.config.get(key)
        if value is None:
            raise RuntimeError(f"Missing required configuration: {key}")
        return value

    @staticmethod
    def _optional_text(value: Any) -> Optional[str]:
        text = str(value).strip() if value is not None else ""
        return text or None
