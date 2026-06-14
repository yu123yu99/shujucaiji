import os
from pathlib import Path

import pytest

from src.config.config_manager import ConfigManager
from src.config.model_roles import (
    MODEL_ROLE_CLASSIFICATION_FINETUNE_BASE,
    MODEL_ROLE_DETECTION_FINETUNE_BASE,
    MODEL_ROLE_SEGMENTATION_FINETUNE_BASE,
    MODEL_ROLE_VIDEO_FRAME_PRELABEL,
    MODEL_SOURCE_ONNX,
    MODEL_SOURCE_PYTORCH,
    get_finetune_base_model_role,
    get_model_role,
    get_public_model_roles,
    resolve_finetune_model_defaults,
)
from src.trainer.task_dispatcher import TrainingTaskDispatcher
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


def test_finetune_base_roles_are_configured_for_supported_tasks():
    config = ConfigManager()

    classification_role = get_finetune_base_model_role(config, "classification")
    detection_role = get_finetune_base_model_role(config, "detection")
    segmentation_role = get_finetune_base_model_role(config, "segmentation")

    assert classification_role.role == MODEL_ROLE_CLASSIFICATION_FINETUNE_BASE
    assert classification_role.model_source == MODEL_SOURCE_PYTORCH
    assert classification_role.task_type == "classification"
    assert classification_role.model_path == os.path.normpath(
        config.get("models.local.roles.classification_finetune_base.model_path")
    )
    assert classification_role.backbone == config.get(
        "models.local.roles.classification_finetune_base.backbone"
    )

    assert detection_role.role == MODEL_ROLE_DETECTION_FINETUNE_BASE
    assert detection_role.model_source == MODEL_SOURCE_PYTORCH
    assert detection_role.task_type == "detection"
    assert detection_role.model_path == os.path.normpath(
        config.get("models.local.roles.detection_finetune_base.model_path")
    )

    assert segmentation_role.role == MODEL_ROLE_SEGMENTATION_FINETUNE_BASE
    assert segmentation_role.model_source == MODEL_SOURCE_PYTORCH
    assert segmentation_role.task_type == "segmentation"
    assert segmentation_role.model_path == os.path.normpath(
        config.get("models.local.roles.segmentation_finetune_base.model_path")
    )
    assert segmentation_role.backbone == config.get(
        "models.local.roles.segmentation_finetune_base.backbone"
    )


def test_public_model_roles_expose_frontend_safe_metadata():
    config = ConfigManager()
    payload = get_public_model_roles(config)

    assert set(payload["fine_tuning"]) == {"classification", "detection", "segmentation"}
    assert payload["fine_tuning"]["classification"]["role"] == MODEL_ROLE_CLASSIFICATION_FINETUNE_BASE
    assert payload["fine_tuning"]["classification"]["backbone"] == config.get(
        "models.local.roles.classification_finetune_base.backbone"
    )
    assert payload["fine_tuning"]["detection"]["model_path"] == os.path.normpath(
        config.get("models.local.roles.detection_finetune_base.model_path")
    )
    assert payload["prelabel"]["video_frame"]["role"] == MODEL_ROLE_VIDEO_FRAME_PRELABEL


def test_finetune_model_defaults_resolve_empty_request_values_from_roles():
    config = ConfigManager()

    model_path, backbone = resolve_finetune_model_defaults(
        config,
        "classification",
        model_path="",
        backbone=None,
    )

    assert model_path == os.path.normpath(
        config.get("models.local.roles.classification_finetune_base.model_path")
    )
    assert backbone == config.get("models.local.roles.classification_finetune_base.backbone")


def test_finetune_model_defaults_preserve_explicit_request_values():
    config = DictConfig({})

    model_path, backbone = resolve_finetune_model_defaults(
        config,
        "classification",
        model_path="data/models/custom.pth",
        backbone="custom_backbone",
    )

    assert model_path == "data/models/custom.pth"
    assert backbone == "custom_backbone"


def test_training_dispatcher_applies_model_role_defaults_before_backend_selection(monkeypatch):
    config = DictConfig({
        "celery.broker_url": "redis://127.0.0.1:6379/0",
        "models.local.roles.classification_finetune_base.model_source": MODEL_SOURCE_PYTORCH,
        "models.local.roles.classification_finetune_base.task_type": "classification",
        "models.local.roles.classification_finetune_base.model_path": "data/models/classifier.pth",
        "models.local.roles.classification_finetune_base.backbone": "resnet50",
    })
    captured = {}

    monkeypatch.setattr("src.trainer.task_dispatcher.is_redis_available", lambda _broker_url: False)

    def fake_dispatch_local(self, db_manager, req):
        captured["db"] = db_manager
        captured["model_path"] = req.model_path
        captured["backbone"] = req.backbone

    monkeypatch.setattr(TrainingTaskDispatcher, "_dispatch_local", fake_dispatch_local)

    class Request:
        model_path = ""
        backbone = ""
        label_map = {"class_a": 0}
        task_type = "classification"
        augment = False
        augment_factor = 1
        device = "cpu"

    db = object()
    mode = TrainingTaskDispatcher(config).dispatch(db, Request())

    assert mode == "local"
    assert captured["db"] is db
    assert captured["model_path"] == os.path.normpath("data/models/classifier.pth")
    assert captured["backbone"] == "resnet50"


def test_video_queue_uses_model_role_instead_of_hardcoded_sample_weight():
    source = read_source("src/processor/video_queue.py")

    assert 'os.path.join("data", "models", "yolov8n.onnx")' not in source
    assert "yolov8n.onnx" not in source
    assert "YOLOv8n" not in source
    assert "MODEL_ROLE_VIDEO_FRAME_PRELABEL" in source
    assert "get_model_role" in source


def test_training_and_export_tools_do_not_embed_sample_weight_defaults():
    detection_tuner = read_source("src/trainer/detection_tuner.py")
    export_tool = read_source("src/inference/export_yolo.py")
    download_tool = read_source("src/inference/download_yolo.py")

    for source in (detection_tuner, export_tool, download_tool):
        assert "yolov8n.pt" not in source
        assert "yolov8n-seg.pt" not in source
        assert "yolov8n.onnx" not in source

    assert "get_finetune_base_model_role" in detection_tuner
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
