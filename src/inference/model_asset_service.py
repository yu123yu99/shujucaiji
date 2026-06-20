import os
import time
from typing import Any, Dict, List

from fastapi import HTTPException

from src.config.config_manager import ConfigManager


class ModelAssetService:
    """管理可供预标注和推理使用的本地模型资产。"""

    def __init__(self, config: ConfigManager):
        self._config = config

    def verify_model_path_safe(self, model_path: str) -> None:
        if not model_path:
            return

        model_dir = self._required_text("storage.model_dir")
        absolute_model_dir = os.path.abspath(model_dir)
        absolute_model_path = os.path.abspath(model_path)

        try:
            common_path = os.path.commonpath(
                [os.path.normcase(absolute_model_dir), os.path.normcase(absolute_model_path)]
            )
        except ValueError:
            common_path = ""

        if common_path != os.path.normcase(absolute_model_dir):
            raise HTTPException(
                status_code=403,
                detail="Access denied. Model path is outside designated models directory.",
            )

    def get_model_list(self) -> List[Dict[str, Any]]:
        model_dir = self._required_text("storage.model_dir")
        allowed_extensions = {
            self._normalize_extension(extension)
            for extension in self._required_list("storage.upload.allowed_model_extensions")
        }
        os.makedirs(model_dir, exist_ok=True)

        models = []
        for filename in os.listdir(model_dir):
            extension = os.path.splitext(filename)[1].lower()
            if extension not in allowed_extensions:
                continue

            file_path = os.path.join(model_dir, filename)
            try:
                stat = os.stat(file_path)
                size_mb = round(stat.st_size / (1024 * 1024), 2)
                updated_at = time.strftime(
                    "%Y-%m-%d %H:%M:%S",
                    time.localtime(stat.st_mtime),
                )
            except OSError:
                size_mb = 0.0
                updated_at = "unknown"

            models.append(
                {
                    "filename": filename,
                    "local_path": file_path,
                    "size_mb": size_mb,
                    "updated_at": updated_at,
                }
            )
        return models

    def _required_text(self, key: str) -> str:
        value = self._config.get(key)
        if value is None or not str(value).strip():
            raise ValueError(f"Missing required configuration: {key}")
        return str(value).strip()

    def _required_list(self, key: str) -> List[str]:
        value = self._config.get(key)
        if value is None:
            raise ValueError(f"Missing required configuration: {key}")
        if isinstance(value, str):
            items = [item.strip() for item in value.split(",")]
        else:
            items = [str(item).strip() for item in value]
        filtered = [item for item in items if item]
        if not filtered:
            raise ValueError(f"Missing required configuration: {key}")
        return filtered

    @staticmethod
    def _normalize_extension(extension: str) -> str:
        normalized = extension.lower()
        return normalized if normalized.startswith(".") else f".{normalized}"
