import os
from dataclasses import dataclass
from typing import Any, Optional

from src.config.config_manager import ConfigManager


MODEL_SOURCE_ONNX = "onnx"
MODEL_SOURCE_PYTORCH = "pytorch"
MODEL_ROLE_VIDEO_FRAME_PRELABEL = "video_frame_prelabel"
MODEL_ROLE_CLASSIFICATION_FINETUNE_BASE = "classification_finetune_base"
MODEL_ROLE_DETECTION_FINETUNE_BASE = "detection_finetune_base"
MODEL_ROLE_SEGMENTATION_FINETUNE_BASE = "segmentation_finetune_base"

FINE_TUNE_BASE_ROLE_BY_TASK = {
    "classification": MODEL_ROLE_CLASSIFICATION_FINETUNE_BASE,
    "detection": MODEL_ROLE_DETECTION_FINETUNE_BASE,
    "segmentation": MODEL_ROLE_SEGMENTATION_FINETUNE_BASE,
}


@dataclass(frozen=True)
class ModelRoleSpec:
    role: str
    model_source: str
    task_type: str
    model_path: str
    backbone: Optional[str] = None
    confidence_threshold: Optional[float] = None

    def to_public_dict(self) -> dict[str, Any]:
        payload = {
            "role": self.role,
            "model_source": self.model_source,
            "task_type": self.task_type,
            "model_path": self.model_path,
        }
        if self.backbone:
            payload["backbone"] = self.backbone
        if self.confidence_threshold is not None:
            payload["confidence_threshold"] = self.confidence_threshold
        return payload


def _require_config_value(config: ConfigManager, key_path: str) -> Any:
    value = config.get(key_path)
    if value in (None, ""):
        raise ValueError(f"Missing required model role configuration: {key_path}")
    return value


def resolve_model_path(model_path: str) -> str:
    if os.path.isabs(model_path):
        return model_path
    return os.path.normpath(model_path)


def get_model_role(config: ConfigManager, role: str) -> ModelRoleSpec:
    base_key = f"models.local.roles.{role}"
    confidence_threshold = config.get(f"{base_key}.confidence_threshold")

    return ModelRoleSpec(
        role=role,
        model_source=str(_require_config_value(config, f"{base_key}.model_source")),
        task_type=str(_require_config_value(config, f"{base_key}.task_type")),
        model_path=resolve_model_path(str(_require_config_value(config, f"{base_key}.model_path"))),
        backbone=config.get(f"{base_key}.backbone"),
        confidence_threshold=float(confidence_threshold) if confidence_threshold is not None else None,
    )


def get_finetune_base_model_role(config: ConfigManager, task_type: str) -> ModelRoleSpec:
    role = FINE_TUNE_BASE_ROLE_BY_TASK.get(task_type)
    if not role:
        raise ValueError(f"Unsupported fine-tuning base model role for task type: {task_type}")
    return get_model_role(config, role)


def resolve_finetune_model_defaults(
    config: ConfigManager,
    task_type: str,
    model_path: Optional[str] = None,
    backbone: Optional[str] = None,
) -> tuple[str, str]:
    if model_path and backbone:
        return model_path, backbone

    role = get_finetune_base_model_role(config, task_type)
    return model_path or role.model_path, backbone or role.backbone or ""


def get_public_model_roles(config: ConfigManager) -> dict[str, Any]:
    return {
        "fine_tuning": {
            task_type: get_model_role(config, role).to_public_dict()
            for task_type, role in FINE_TUNE_BASE_ROLE_BY_TASK.items()
        },
        "prelabel": {
            "video_frame": get_model_role(config, MODEL_ROLE_VIDEO_FRAME_PRELABEL).to_public_dict()
        },
    }
