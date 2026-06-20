import json

from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api.routes.config import router as config_router
from src.api.routes.inference import router as inference_router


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


def _client_with_state_db():
    app = FastAPI()
    app.state.config = FakeConfig()
    app.state.db = FalseyFakeDB()
    app.include_router(config_router, prefix="/api")
    return TestClient(app), app.state.db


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


def test_config_model_roles_returns_prelabel_defaults_only():
    client, _state_db = _client_with_state_db()
    config = client.app.state.config
    config.set("models.local.roles.video_frame_prelabel.model_source", "onnx")
    config.set("models.local.roles.video_frame_prelabel.task_type", "detection")
    config.set("models.local.roles.video_frame_prelabel.model_path", "data/models/prelabel.onnx")
    config.set("models.local.roles.video_frame_prelabel.confidence_threshold", 0.35)

    response = client.get("/api/config/model-roles")

    assert response.status_code == 200
    payload = response.json()
    assert "fine_tuning" not in payload
    assert payload["prelabel"]["video_frame"]["confidence_threshold"] == 0.35


def test_auto_prelabel_rejects_invalid_source_before_dispatch():
    app = FastAPI()
    app.state.config = FakeConfig()
    app.state.db = FalseyFakeDB()
    app.include_router(inference_router, prefix="/api")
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
