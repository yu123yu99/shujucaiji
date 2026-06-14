import asyncio
from pathlib import Path
from types import SimpleNamespace

from src.config.annotation_tasks import (
    FINETUNE_TRAINER_CLASSIFICATION,
    FINETUNE_TRAINER_DETECTION,
    PREDICTION_CLASSIFICATION,
    PREDICTION_DETECTION,
    TASK_CLASSIFICATION,
    TASK_DETECTION,
    TASK_LIDAR_3D,
    TASK_SEGMENTATION,
    get_api_prediction_prompt,
    get_finetune_task_keys,
    get_finetune_trainer_mode,
    get_prelabel_prediction_mode,
    get_prelabel_task_keys,
)
from src.trainer.prelabel_dispatcher import AutoPrelabelRequest, validate_auto_prelabel_request


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def read_source(relative_path: str) -> str:
    return (PROJECT_ROOT / relative_path).read_text(encoding="utf-8")


def test_annotation_task_registry_captures_current_capabilities():
    assert get_prelabel_task_keys() == {TASK_CLASSIFICATION, TASK_DETECTION}
    assert get_finetune_task_keys() == {
        TASK_CLASSIFICATION,
        TASK_DETECTION,
        TASK_SEGMENTATION,
    }

    assert get_prelabel_prediction_mode(TASK_CLASSIFICATION) == PREDICTION_CLASSIFICATION
    assert get_prelabel_prediction_mode(TASK_DETECTION) == PREDICTION_DETECTION
    assert get_prelabel_prediction_mode(TASK_SEGMENTATION) is None
    assert get_prelabel_prediction_mode(TASK_LIDAR_3D) is None

    assert get_finetune_trainer_mode(TASK_CLASSIFICATION) == FINETUNE_TRAINER_CLASSIFICATION
    assert get_finetune_trainer_mode(TASK_DETECTION) == FINETUNE_TRAINER_DETECTION
    assert get_finetune_trainer_mode(TASK_SEGMENTATION) == FINETUNE_TRAINER_DETECTION
    assert get_finetune_trainer_mode(TASK_LIDAR_3D) is None


def test_api_prediction_prompts_are_generic_and_registered():
    classification_prompt = get_api_prediction_prompt(PREDICTION_CLASSIFICATION)
    detection_prompt = get_api_prediction_prompt(PREDICTION_DETECTION)

    assert "class_name" in classification_prompt
    assert "object_name" in detection_prompt
    assert "cat" not in detection_prompt
    assert "dog" not in classification_prompt


def test_auto_prelabel_validation_uses_task_registry():
    valid = AutoPrelabelRequest(model_source="api", task_type=TASK_DETECTION)
    assert validate_auto_prelabel_request(valid) is None

    unsupported = AutoPrelabelRequest(model_source="api", task_type=TASK_SEGMENTATION)
    message = validate_auto_prelabel_request(unsupported)
    assert message is not None
    assert "unsupported pre-label task type" in message
    assert TASK_CLASSIFICATION in message
    assert TASK_DETECTION in message


def test_predict_prelabel_routes_through_registered_prediction_mode(monkeypatch):
    from src.api.routes import finetune

    class FakeFinetuneService:
        def __init__(self, config):
            self.config = config

        def verify_model_path_safe(self, model_path):
            return None

    class FakeDB:
        def get_image_by_id(self, image_id):
            return {"id": image_id, "local_path": "data/raw/fake.jpg"}

    class FakeAdapter:
        def predict_classification(self, image_path):
            return {"label": "class_a", "confidence": 0.9}

        def predict_detection(self, image_path):
            return [{"label": "object_a", "confidence": 0.8, "box": [0.1, 0.2, 0.8, 0.9]}]

    class FakePool:
        def get_model(self, model_key, factory):
            return FakeAdapter()

    monkeypatch.setattr(finetune, "FinetuneService", FakeFinetuneService)
    monkeypatch.setattr(finetune, "ModelPool", FakePool)

    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(config=object(), db=FakeDB())))

    classification_response = asyncio.run(
        finetune.predict_prelabel(
            finetune.PredictRequest(
                image_id=1,
                model_source="api",
                task_type=TASK_CLASSIFICATION,
            ),
            request,
        )
    )
    detection_response = asyncio.run(
        finetune.predict_prelabel(
            finetune.PredictRequest(
                image_id=1,
                model_source="api",
                task_type=TASK_DETECTION,
            ),
            request,
        )
    )

    assert classification_response == {
        "task_type": PREDICTION_CLASSIFICATION,
        "result": {"label": "class_a", "confidence": 0.9},
    }
    assert detection_response == {
        "task_type": PREDICTION_DETECTION,
        "results": [{"label": "object_a", "confidence": 0.8, "box": [0.1, 0.2, 0.8, 0.9]}],
    }


def test_task_type_policy_stays_centralized_in_backend_sources():
    prelabel_source = read_source("src/trainer/prelabel_dispatcher.py")
    finetune_source = read_source("src/api/routes/finetune.py")
    local_dispatcher_source = read_source("src/trainer/task_dispatcher.py")
    celery_source = read_source("src/trainer/celery_app.py")
    api_adapter_source = read_source("src/inference/api_adapter.py")

    assert '_ALLOWED_PRELABEL_TASK_TYPES = {"classification", "detection"}' not in prelabel_source
    assert "req.task_type == 'classification'" not in prelabel_source
    assert "req.task_type == 'detection'" not in prelabel_source
    assert "get_prelabel_prediction_mode" in finetune_source
    assert 'req.task_type in ["detection", "segmentation"]' not in local_dispatcher_source
    assert 'task_type in ["detection", "segmentation"]' not in celery_source
    assert "get_api_prediction_prompt" in api_adapter_source
    assert '"cat"' not in api_adapter_source
