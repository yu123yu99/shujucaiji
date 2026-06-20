import json
import os

from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api.routes.integration import router as integration_router


class FakeConfig:
    def __init__(self, tmp_path):
        self.values = {
            "training_preparation.minimum_samples": 1,
            "dataset_versions.training_ready_min_samples": 1,
            "dataset_versions.status_key_prefix": "dataset_version_",
            "training_preparation.task_types": ["detection"],
            "training_preparation.export_formats": ["yolo", "webdataset"],
            "training_preparation.snapshot.enabled": True,
            "training_preparation.snapshot.status_key": "training_preparation_snapshot",
            "training_preparation.snapshot.ttl_seconds": 3600,
            "training_preparation.ready_action.key": "handoff_training_package",
            "training_preparation.ready_action.label": "交付训练数据包",
            "training_preparation.ready_action.description": (
                "已有可复用数据集版本满足训练准备条件，可交付给外部训练流程。"
            ),
            "workflow.next_actions": {
                "handoff_training_package": {
                    "target_tab": "model",
                    "target_section": "dataset_versions",
                    "cta_label": "查看可交付版本",
                },
                "create_dataset_version": {
                    "target_tab": "model",
                    "target_section": "dataset_versions",
                    "cta_label": "前往版本固化",
                },
                "annotate_data": {
                    "target_tab": "labeler",
                    "target_section": "asset_annotation",
                    "cta_label": "进入标注工作台",
                },
            },
            "storage.dataset_version_dir": str(tmp_path / "dataset_versions"),
        }

    def get(self, key, default=None):
        return self.values.get(key, default)


class TrainingPreparationFakeDB:
    def __init__(self, image_path, *, include_ready_version=True):
        self.status = {}
        self.image_path = str(image_path)
        self.images = [
            {
                "id": 1,
                "filename": os.path.basename(self.image_path),
                "local_path": self.image_path,
                "status": "labeled",
                "file_available": True,
            }
        ]
        self.annotations = {
            1: [
                {
                    "annotation_type": "detection",
                    "label": "general_object",
                    "box": [0.1, 0.1, 0.8, 0.8],
                }
            ]
        }
        if include_ready_version:
            self.set_system_status(
                "dataset_version_ds_ready",
                json.dumps(
                    {
                        "version_id": "ds_ready",
                        "name": "ready reusable dataset",
                        "status": "ready",
                        "training_ready": True,
                        "created_at": "2026-06-18T00:00:00+00:00",
                        "summary": {
                            "sample_count": 1,
                            "export_format": "yolo",
                        },
                        "artifacts": {
                            "export": {
                                "format": "yolo",
                                "path": self.image_path,
                            }
                        },
                        "readiness": {
                            "training_ready": True,
                            "sample_count": 1,
                            "min_samples": 1,
                            "blockers": [],
                        },
                    },
                    ensure_ascii=False,
                ),
            )
        self.labeled_dataset_call_count = 0
        self.image_list_call_count = 0
        self.source_revision_seed = "rev-1"

    def get_all_images(self, include_missing=True):
        self.image_list_call_count += 1
        return list(self.images)

    def get_annotations_for_image(self, image_id):
        return list(self.annotations.get(image_id, []))

    def get_annotation_history(self, image_id, annotation_type):
        return []

    def get_labeled_dataset(self, task_type):
        self.labeled_dataset_call_count += 1
        if task_type != "detection":
            return []
        if not self.images:
            return []
        return [
            {
                "local_path": self.image_path,
                "label": "general_object",
                "box": "[0.1, 0.1, 0.8, 0.8]",
                "polygon": None,
            }
        ]

    def get_system_status(self, key):
        return self.status.get(key)

    def set_system_status(self, key, value):
        self.status[key] = value

    def get_training_preparation_source_revision(self):
        return self.source_revision_seed


def _client(tmp_path, *, include_ready_version=True):
    image_path = tmp_path / "sample.jpg"
    image_path.write_bytes(b"image bytes")

    app = FastAPI()
    app.state.config = FakeConfig(tmp_path)
    app.state.db = TrainingPreparationFakeDB(
        image_path,
        include_ready_version=include_ready_version,
    )
    app.include_router(integration_router, prefix="/api")
    return TestClient(app)


def test_training_preparation_summary_unifies_task_export_and_version_readiness(tmp_path):
    client = _client(tmp_path, include_ready_version=True)

    response = client.get("/api/integration/training-preparation/summary")

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ready"
    assert payload["ready"] is True
    assert payload["current_dataset_ready"] is True
    assert payload["dataset_versions"]["total_count"] == 1
    assert payload["dataset_versions"]["ready_count"] == 1
    assert payload["recommended"]["dataset_version_id"] == "ds_ready"
    assert payload["recommended"]["task_type"] == "detection"
    assert payload["recommended"]["export_format"] == "yolo"
    assert payload["tasks"][0]["task_type"] == "detection"
    assert payload["tasks"][0]["ready"] is True
    assert payload["tasks"][0]["derived_label_map"] == {"general_object": 0}
    assert [item["format"] for item in payload["export_formats"]] == ["yolo", "webdataset"]
    assert payload["export_formats"][0]["ready"] is True
    assert payload["next_actions"][0]["key"] == "handoff_training_package"
    assert payload["next_actions"][0]["label"] == "交付训练数据包"
    assert payload["next_actions"][0]["target_tab"] == "model"
    assert payload["next_actions"][0]["target_section"] == "dataset_versions"
    assert payload["next_actions"][0]["cta_label"] == "查看可交付版本"


def test_training_preparation_summary_guides_current_dataset_to_versioning(tmp_path):
    client = _client(tmp_path, include_ready_version=False)

    response = client.get("/api/integration/training-preparation/summary")

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "attention"
    assert payload["ready"] is False
    assert payload["current_dataset_ready"] is True
    assert payload["dataset_versions"]["ready_count"] == 0
    assert payload["recommended"]["task_type"] == "detection"
    assert payload["recommended"]["export_format"] == "yolo"
    assert payload["next_actions"][0]["key"] == "create_dataset_version"
    assert payload["next_actions"][0]["target_tab"] == "model"
    assert payload["next_actions"][0]["target_section"] == "dataset_versions"
    assert payload["next_actions"][0]["cta_label"] == "前往版本固化"


def test_training_preparation_readiness_endpoint_uses_product_aligned_route(tmp_path):
    client = _client(tmp_path, include_ready_version=True)

    response = client.post(
        "/api/integration/training-preparation/readiness",
        json={
            "label_map": {"general_object": 0},
            "task_type": "detection",
            "dataset_version_id": "ds_ready",
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["ready"] is True
    assert payload["dataset_version"]["version_id"] == "ds_ready"
    assert payload["dataset_version"]["export_format"] == "yolo"


def test_training_preparation_summary_reuses_fresh_snapshot_without_rescanning(tmp_path):
    client = _client(tmp_path, include_ready_version=True)
    db = client.app.state.db

    first_response = client.get("/api/integration/training-preparation/summary")
    first_payload = first_response.json()
    first_labeled_calls = db.labeled_dataset_call_count
    first_image_calls = db.image_list_call_count

    db.status = {
        "training_preparation_snapshot": db.get_system_status("training_preparation_snapshot")
    }
    db.annotations = {}
    db.images = []

    second_response = client.get("/api/integration/training-preparation/summary")

    assert first_response.status_code == 200
    assert second_response.status_code == 200
    second_payload = second_response.json()
    assert first_payload["snapshot"]["cache_hit"] is False
    assert first_payload["snapshot"]["trigger"] == "auto"
    assert first_payload["snapshot"]["stale"] is False
    assert second_payload["snapshot"]["cache_hit"] is True
    assert second_payload["snapshot"]["trigger"] == "cache"
    assert second_payload["recommended"]["dataset_version_id"] == "ds_ready"
    assert db.labeled_dataset_call_count == first_labeled_calls
    assert db.image_list_call_count == first_image_calls
    assert db.get_system_status("training_preparation_snapshot")


def test_training_preparation_summary_refresh_endpoint_forces_recalculation(tmp_path):
    client = _client(tmp_path, include_ready_version=True)
    db = client.app.state.db

    initial_response = client.get("/api/integration/training-preparation/summary")
    assert initial_response.status_code == 200

    db.status = {
        "training_preparation_snapshot": db.get_system_status("training_preparation_snapshot")
    }
    db.annotations = {}
    db.images = []

    refresh_response = client.post("/api/integration/training-preparation/summary/refresh")

    assert refresh_response.status_code == 200
    payload = refresh_response.json()
    assert payload["snapshot"]["cache_hit"] is False
    assert payload["snapshot"]["trigger"] == "manual"
    assert payload["snapshot"]["stale"] is False
    assert payload["status"] == "empty"
    assert payload["ready"] is False
    assert payload["dataset_versions"]["ready_count"] == 0
    assert payload["next_actions"][0]["key"] == "annotate_data"
    assert payload["next_actions"][0]["target_tab"] == "labeler"
    assert payload["next_actions"][0]["target_section"] == "asset_annotation"
    assert payload["next_actions"][0]["cta_label"] == "进入标注工作台"


def test_training_preparation_summary_auto_refreshes_expired_snapshot(tmp_path):
    client = _client(tmp_path, include_ready_version=True)
    db = client.app.state.db

    first_response = client.get("/api/integration/training-preparation/summary")
    assert first_response.status_code == 200
    stored = json.loads(db.get_system_status("training_preparation_snapshot"))
    stored["generated_at"] = "2000-01-01T00:00:00+00:00"
    db.set_system_status("training_preparation_snapshot", json.dumps(stored))

    db.status = {
        "training_preparation_snapshot": db.get_system_status("training_preparation_snapshot")
    }
    db.annotations = {}
    db.images = []
    client.app.state.config.values["training_preparation.snapshot.ttl_seconds"] = 1

    response = client.get("/api/integration/training-preparation/summary")

    assert response.status_code == 200
    payload = response.json()
    assert payload["snapshot"]["cache_hit"] is False
    assert payload["snapshot"]["trigger"] == "auto"
    assert payload["snapshot"]["stale"] is False
    assert "ttl_expired" in payload["snapshot"]["stale_reasons"]
    assert payload["status"] == "empty"


def test_training_preparation_summary_auto_refreshes_when_source_revision_changes(tmp_path):
    client = _client(tmp_path, include_ready_version=True)
    db = client.app.state.db

    first_response = client.get("/api/integration/training-preparation/summary")
    first_payload = first_response.json()
    assert first_response.status_code == 200
    assert first_payload["status"] == "ready"

    db.status = {
        "training_preparation_snapshot": db.get_system_status("training_preparation_snapshot")
    }
    db.source_revision_seed = "rev-2"
    db.annotations = {}
    db.images = []

    second_response = client.get("/api/integration/training-preparation/summary")

    assert second_response.status_code == 200
    payload = second_response.json()
    assert payload["snapshot"]["cache_hit"] is False
    assert payload["snapshot"]["trigger"] == "auto"
    assert "source_changed" in payload["snapshot"]["stale_reasons"]
    assert payload["status"] == "empty"
    assert payload["recommended"]["dataset_version_id"] is None


def test_training_preparation_summary_auto_refreshes_when_config_changes(tmp_path):
    client = _client(tmp_path, include_ready_version=False)

    first_response = client.get("/api/integration/training-preparation/summary")
    first_payload = first_response.json()
    assert first_response.status_code == 200
    assert first_payload["status"] == "attention"
    assert first_payload["current_dataset_ready"] is True

    client.app.state.config.values["training_preparation.export_formats"] = ["imagenet"]

    second_response = client.get("/api/integration/training-preparation/summary")

    assert second_response.status_code == 200
    payload = second_response.json()
    assert payload["snapshot"]["cache_hit"] is False
    assert payload["snapshot"]["trigger"] == "auto"
    assert "source_changed" in payload["snapshot"]["stale_reasons"]
    assert payload["status"] == "blocked"
    assert payload["current_dataset_ready"] is False
    assert [item["format"] for item in payload["export_formats"]] == ["imagenet"]
