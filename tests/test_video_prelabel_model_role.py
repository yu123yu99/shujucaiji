import os
from pathlib import Path

import pytest

from src.config.config_manager import ConfigManager
from src.config.model_roles import (
    MODEL_ROLE_VIDEO_FRAME_PRELABEL,
    MODEL_SOURCE_ONNX,
    get_model_role,
    get_public_model_roles,
)
from src.processor.video_queue import _load_video_prelabel_role


PROJECT_ROOT = Path(__file__).resolve().parents[1]


class DictConfig:
    def __init__(self, values):
        self.values = values

    def get(self, key_path, default=None):
        return self.values.get(key_path, default)


def read_source(relative_path: str) -> str:
    return (PROJECT_ROOT / relative_path).read_text(encoding="utf-8")


def test_video_frame_prelabel_model_role_is_configured():
    config = ConfigManager()
    role = get_model_role(config, MODEL_ROLE_VIDEO_FRAME_PRELABEL)

    assert role.model_source == MODEL_SOURCE_ONNX
    assert role.task_type == "detection"
    assert role.model_path == os.path.normpath(
        config.get("models.local.roles.video_frame_prelabel.model_path")
    )
    assert role.confidence_threshold == float(
        config.get("models.local.roles.video_frame_prelabel.confidence_threshold")
    )


def test_public_model_roles_expose_prelabel_metadata():
    config = ConfigManager()
    payload = get_public_model_roles(config)

    assert payload["prelabel"]["video_frame"]["role"] == MODEL_ROLE_VIDEO_FRAME_PRELABEL
    assert payload["prelabel"]["video_frame"]["model_source"] == MODEL_SOURCE_ONNX


def test_video_queue_uses_model_role_instead_of_hardcoded_sample_weight():
    source = read_source("src/processor/video_queue.py")

    assert 'os.path.join("data", "models", "yolov8n.onnx")' not in source
    assert "yolov8n.onnx" not in source
    assert "YOLOv8n" not in source
    assert "MODEL_ROLE_VIDEO_FRAME_PRELABEL" in source
    assert "get_model_role" in source


def test_inference_export_tools_do_not_embed_sample_weight_defaults():
    export_tool = read_source("src/inference/export_yolo.py")
    download_tool = read_source("src/inference/download_yolo.py")

    for source in (export_tool, download_tool):
        assert "yolov8n.pt" not in source
        assert "yolov8n-seg.pt" not in source
        assert "yolov8n.onnx" not in source

    assert "Missing required configuration" in export_tool
    assert "Missing required configuration" in download_tool


def test_video_prelabel_role_rejects_unsupported_model_source():
    config = DictConfig({
        "models.local.roles.video_frame_prelabel.model_source": "api",
        "models.local.roles.video_frame_prelabel.task_type": "detection",
        "models.local.roles.video_frame_prelabel.model_path": "data/models/remote",
        "models.local.roles.video_frame_prelabel.confidence_threshold": 0.25,
    })

    with pytest.raises(ValueError, match="currently supports 'onnx'"):
        _load_video_prelabel_role(config)
