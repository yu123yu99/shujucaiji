import asyncio
import json
import os

from fastapi import FastAPI
from fastapi import WebSocketDisconnect
from fastapi.testclient import TestClient

from src.api.routes.config import router as config_router
from src.api.routes.finetune import router as finetune_router
from src.api.routes.finetune import websocket_finetune_status


class FakeConfig:
    def __init__(self):
        self.values = {
            "calibration.T.x": 9.0,
            "calibration.T.y": 8.0,
            "calibration.T.z": 7.0,
            "calibration.pitch": 6.0,
            "calibration.K.fx": 5.0,
            "calibration.K.fy": 4.0,
            "calibration.K.cx": 3.0,
            "calibration.K.cy": 2.0,
            "calibration.groundZ": 1.0,
            "celery.heartbeat_timeout": 30.0,
            "celery.worker_prefetch_multiplier": 1,
        }

    def get(self, key, default=None):
        return self.values.get(key, default)

    def set(self, key, value):
        self.values[key] = value

    def save_config(self):
        return None


class FalseyFakeDB:
    def __init__(self):
        self.status = {
            "camera_calibration": json.dumps(
                {
                    "T": {"x": 1.0, "y": 2.0, "z": 3.0},
                    "pitch": 4.0,
                    "K": {"fx": 5.0, "fy": 6.0, "cx": 7.0, "cy": 8.0},
                    "groundZ": -1.2,
                }
            )
        }

    def __bool__(self):
        return False

    def get_system_status(self, key):
        return self.status.get(key)

    def set_system_status(self, key, value):
        self.status[key] = value

    def get_all_celery_workers(self):
        return []

    def get_labeled_dataset(self, task_type):
        return [
            {
                "local_path": __file__,
                "label": "class_a",
                "box": "[0.1, 0.1, 0.5, 0.5]" if task_type == "detection" else None,
                "polygon": (
                    "[[0.1, 0.1], [0.8, 0.1], [0.4, 0.8]]"
                    if task_type == "segmentation"
                    else None
                ),
            }
            for _ in range(10)
        ]


def _client_with_state_db():
    app = FastAPI()
    app.state.config = FakeConfig()
    app.state.db = FalseyFakeDB()
    app.include_router(config_router, prefix="/api")
    return TestClient(app), app.state.db


def _client_with_config_only():
    app = FastAPI()
    app.state.config = FakeConfig()
    app.include_router(finetune_router, prefix="/api")
    return TestClient(app), app.state.config


def test_config_calibration_reads_database_from_request_state(monkeypatch):
    class ExplodingDBManager:
        def __init__(self, *_args, **_kwargs):
            raise AssertionError("route must use request.app.state.db")

    import src.db.db_manager

    monkeypatch.setattr(src.db.db_manager, "DBManager", ExplodingDBManager)
    client, state_db = _client_with_state_db()

    response = client.get("/api/config/calibration")

    assert response.status_code == 200
    assert response.json()["T"] == {"x": 1.0, "y": 2.0, "z": 3.0}
    assert state_db.get_system_status("camera_calibration") is not None


def test_celery_workers_reads_database_from_falsey_request_state(monkeypatch):
    class ExplodingDBManager:
        def __init__(self, *_args, **_kwargs):
            raise AssertionError("route must not replace a falsey app.state.db")

    import src.db.db_manager

    monkeypatch.setattr(src.db.db_manager, "DBManager", ExplodingDBManager)
    client, _state_db = _client_with_state_db()

    response = client.get("/api/celery/workers")

    assert response.status_code == 200
    assert response.json() == []


def test_config_model_roles_returns_frontend_defaults():
    client, _state_db = _client_with_state_db()
    config = client.app.state.config
    config.set("models.local.roles.classification_finetune_base.model_source", "pytorch")
    config.set("models.local.roles.classification_finetune_base.task_type", "classification")
    config.set("models.local.roles.classification_finetune_base.model_path", "data/models/classifier.pth")
    config.set("models.local.roles.classification_finetune_base.backbone", "resnet50")
    config.set("models.local.roles.detection_finetune_base.model_source", "pytorch")
    config.set("models.local.roles.detection_finetune_base.task_type", "detection")
    config.set("models.local.roles.detection_finetune_base.model_path", "data/models/detector.pt")
    config.set("models.local.roles.detection_finetune_base.backbone", "detector_backbone")
    config.set("models.local.roles.segmentation_finetune_base.model_source", "pytorch")
    config.set("models.local.roles.segmentation_finetune_base.task_type", "segmentation")
    config.set("models.local.roles.segmentation_finetune_base.model_path", "data/models/segmenter.pt")
    config.set("models.local.roles.segmentation_finetune_base.backbone", "segmenter_backbone")
    config.set("models.local.roles.video_frame_prelabel.model_source", "onnx")
    config.set("models.local.roles.video_frame_prelabel.task_type", "detection")
    config.set("models.local.roles.video_frame_prelabel.model_path", "data/models/prelabel.onnx")
    config.set("models.local.roles.video_frame_prelabel.confidence_threshold", 0.35)

    response = client.get("/api/config/model-roles")

    assert response.status_code == 200
    payload = response.json()
    assert payload["fine_tuning"]["classification"]["model_path"] == os.path.normpath("data/models/classifier.pth")
    assert payload["fine_tuning"]["classification"]["backbone"] == "resnet50"
    assert payload["fine_tuning"]["detection"]["backbone"] == "detector_backbone"
    assert payload["fine_tuning"]["segmentation"]["model_path"] == os.path.normpath("data/models/segmenter.pt")
    assert payload["prelabel"]["video_frame"]["confidence_threshold"] == 0.35


def test_finetune_status_reads_config_from_request_state(monkeypatch):
    captured = {}

    class FakeFinetuneService:
        def __init__(self, config):
            captured["config"] = config

        def check_and_reset_stale_task(self):
            return {"status": "training", "task_id": "task-1"}

    monkeypatch.setattr("src.api.routes.finetune.FinetuneService", FakeFinetuneService)
    monkeypatch.setattr("src.api.routes.finetune.read_current_training_task_id", lambda: "task-1")

    client, config = _client_with_config_only()

    response = client.get("/api/finetune/status?task_id=task-1")

    assert response.status_code == 200
    assert captured["config"] is config


def test_finetune_start_passes_task_id_without_mutating_pydantic_request(monkeypatch):
    captured = {}

    class FakeFinetuneService:
        def __init__(self, config):
            captured["service_config"] = config

        def try_start_finetune_task(self, req, db):
            captured["service_request_class"] = req.__class__.__name__
            captured["db"] = db
            return "task-from-service"

    class FakeDispatcher:
        def __init__(self, config):
            captured["dispatcher_config"] = config

        def dispatch(self, db, req):
            captured["dispatch_db"] = db
            captured["dispatch_task_id"] = req.task_id
            captured["dispatch_model_path"] = req.model_path
            return "fake"

    monkeypatch.setattr("src.api.routes.finetune.FinetuneService", FakeFinetuneService)
    monkeypatch.setattr("src.trainer.task_dispatcher.TrainingTaskDispatcher", FakeDispatcher)

    app = FastAPI()
    app.state.config = FakeConfig()
    app.state.db = FalseyFakeDB()
    app.include_router(finetune_router, prefix="/api")
    client = TestClient(app)

    response = client.post(
        "/api/finetune",
        json={
            "model_path": "data/models/fake.pth",
            "backbone": "resnet18",
            "label_map": {"class_a": 0},
            "task_type": "classification",
            "augment": False,
            "augment_factor": 1,
            "device": "cpu",
        },
    )

    assert response.status_code == 200
    assert response.json()["task_id"] == "task-from-service"
    assert captured["service_request_class"] == "FineTuneRequest"
    assert captured["dispatch_task_id"] == "task-from-service"
    assert captured["dispatch_model_path"] == "data/models/fake.pth"
    assert captured["db"] is app.state.db
    assert captured["dispatch_db"] is app.state.db


def test_finetune_readiness_endpoint_returns_structured_report():
    client, config = _client_with_config_only()
    client.app.state.db = FalseyFakeDB()
    config.set("training.min_fine_tune_samples", 10)

    response = client.post(
        "/api/finetune/readiness",
        json={
            "label_map": {"class_a": 0},
            "task_type": "classification",
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["ready"] is True
    assert payload["usable_samples"] == 10
    assert payload["minimum_samples"] == 10
    assert payload["blockers"] == []


def test_finetune_start_rejects_unready_dataset_before_task_state_changes(monkeypatch):
    class EmptyDB(FalseyFakeDB):
        def get_labeled_dataset(self, task_type):
            return []

    class ExplodingFinetuneService:
        def __init__(self, _config):
            pass

        def try_start_finetune_task(self, _req, _db):
            raise AssertionError("unready data must not acquire the training lock or write task state")

    monkeypatch.setattr("src.api.routes.finetune.FinetuneService", ExplodingFinetuneService)

    app = FastAPI()
    app.state.config = FakeConfig()
    app.state.config.set("training.min_fine_tune_samples", 10)
    app.state.db = EmptyDB()
    app.include_router(finetune_router, prefix="/api")
    client = TestClient(app)

    response = client.post(
        "/api/finetune",
        json={
            "model_path": "data/models/fake.pth",
            "backbone": "resnet18",
            "label_map": {"class_a": 0},
            "task_type": "classification",
            "augment": False,
            "augment_factor": 1,
            "device": "cpu",
        },
    )

    assert response.status_code == 400
    detail = response.json()["detail"]
    assert detail["message"] == "训练数据尚未就绪"
    assert detail["readiness"]["ready"] is False
    assert detail["readiness"]["usable_samples"] == 0


def test_finetune_start_resolves_empty_model_defaults_from_backend_roles(monkeypatch):
    captured = {}

    class FakeFinetuneService:
        def __init__(self, config):
            captured["service_config"] = config

        def try_start_finetune_task(self, req, db):
            captured["service_model_path"] = req.model_path
            captured["service_backbone"] = req.backbone
            captured["db"] = db
            return "task-with-defaults"

    class FakeDispatcher:
        def __init__(self, config):
            captured["dispatcher_config"] = config

        def dispatch(self, db, req):
            captured["dispatch_db"] = db
            captured["dispatch_model_path"] = req.model_path
            captured["dispatch_backbone"] = req.backbone
            captured["dispatch_task_id"] = req.task_id
            return "fake"

    monkeypatch.setattr("src.api.routes.finetune.FinetuneService", FakeFinetuneService)
    monkeypatch.setattr("src.trainer.task_dispatcher.TrainingTaskDispatcher", FakeDispatcher)

    app = FastAPI()
    app.state.config = FakeConfig()
    app.state.config.set("models.local.roles.classification_finetune_base.model_source", "pytorch")
    app.state.config.set("models.local.roles.classification_finetune_base.task_type", "classification")
    app.state.config.set("models.local.roles.classification_finetune_base.model_path", "data/models/configured-classifier.pth")
    app.state.config.set("models.local.roles.classification_finetune_base.backbone", "resnet50")
    app.state.db = FalseyFakeDB()
    app.include_router(finetune_router, prefix="/api")
    client = TestClient(app)

    response = client.post(
        "/api/finetune",
        json={
            "label_map": {"class_a": 0},
            "task_type": "classification",
            "augment": False,
            "augment_factor": 1,
            "device": "cpu",
        },
    )

    assert response.status_code == 200
    assert response.json()["task_id"] == "task-with-defaults"
    assert captured["service_model_path"] == os.path.normpath("data/models/configured-classifier.pth")
    assert captured["service_backbone"] == "resnet50"
    assert captured["dispatch_model_path"] == os.path.normpath("data/models/configured-classifier.pth")
    assert captured["dispatch_backbone"] == "resnet50"
    assert captured["dispatch_task_id"] == "task-with-defaults"
    assert captured["db"] is app.state.db
    assert captured["dispatch_db"] is app.state.db


def test_finetune_start_blocks_waiting_training_status(monkeypatch):
    monkeypatch.setattr(
        "src.trainer.finetune_service.read_training_status",
        lambda: {"status": "waiting", "message": "retry scheduled"},
    )

    app = FastAPI()
    app.state.config = FakeConfig()
    app.state.db = FalseyFakeDB()
    app.include_router(finetune_router, prefix="/api")
    client = TestClient(app)

    response = client.post(
        "/api/finetune",
        json={
            "model_path": "data/models/fake.pth",
            "backbone": "resnet18",
            "label_map": {"class_a": 0},
            "task_type": "classification",
            "augment": False,
            "augment_factor": 1,
            "device": "cpu",
        },
    )

    assert response.status_code == 400
    assert "already running or scheduled" in response.json()["detail"]


def test_auto_prelabel_rejects_invalid_source_before_dispatch():
    app = FastAPI()
    app.state.config = FakeConfig()
    app.state.db = FalseyFakeDB()
    app.include_router(finetune_router, prefix="/api")
    client = TestClient(app)

    response = client.post(
        "/api/auto-prelabel",
        json={
            "model_source": "unknown-source",
            "task_type": "detection",
            "confidence_threshold": 0.25,
        },
    )

    assert response.status_code == 400
    assert "Unknown model source" in response.json()["detail"]


def test_finetune_status_websocket_reads_config_from_app_state(monkeypatch):
    captured = {}
    sent_payloads = []

    class FakeFinetuneService:
        def __init__(self, config):
            captured["config"] = config

        def check_and_reset_stale_task(self):
            return {"status": "training", "task_id": "task-1"}

    class FakeWebSocket:
        def __init__(self, config):
            app = FastAPI()
            app.state.config = config
            self.app = app
            self.accepted = False

        async def accept(self):
            self.accepted = True

        async def send_json(self, payload):
            sent_payloads.append(payload)

    async def stop_after_one_tick(_seconds):
        raise WebSocketDisconnect()

    monkeypatch.setattr("src.api.routes.finetune.FinetuneService", FakeFinetuneService)
    monkeypatch.setattr("src.api.routes.finetune.asyncio.sleep", stop_after_one_tick)

    config = FakeConfig()
    websocket = FakeWebSocket(config)

    asyncio.run(websocket_finetune_status(websocket))

    assert websocket.accepted is True
    assert captured["config"] is config
    assert sent_payloads[0]["task_id"] == "task-1"
