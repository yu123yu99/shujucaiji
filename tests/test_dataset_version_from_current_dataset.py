import json
import os
import zipfile

from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api.routes.integration import router as integration_router


class FakeConfig:
    def __init__(self, tmp_path):
        self.values = {
            "storage.dataset_version_dir": str(tmp_path / "dataset_versions"),
            "storage.export_dir": str(tmp_path / "exports"),
            "storage.export_temp_dir": str(tmp_path / "export_tmp"),
            "dataset_versions.training_ready_min_samples": 1,
            "dataset_versions.status_key_prefix": "dataset_version_",
            "dataset_versions.handoff_manifest_suffix": ".handoff.json",
            "dataset_versions.handoff_manifest_schema_version": "1.0",
            "dataset_versions.handoff_manifest_purpose": "external_training_preparation_handoff",
            "dataset_versions.handoff_manifest_platform_role": "prepare_and_package_data_only",
            "dataset_versions.handoff_manifest_in_platform_training": False,
            "export.package_verification.enabled": True,
            "export.package_verification.allowed_extensions": [".zip"],
            "export.package_verification.max_entries": 100,
            "export.package_verification.max_total_uncompressed_bytes": 1048576,
            "export.package_verification.max_compression_ratio": 100.0,
            "export.package_verification.max_manifest_bytes": 65536,
            "export.package_verification.hash_chunk_size_bytes": 4096,
            "export.manifest.filename": "manifest.jsonl",
            "export.manifest.metadata_filename": "dataset.json",
        }

    def get(self, key, default=None):
        return self.values.get(key, default)

    def set(self, key, value):
        self.values[key] = value


class CurrentDatasetFakeDB:
    def __init__(self, image_path):
        self.status = {}
        self.images = [
            {
                "id": 101,
                "filename": os.path.basename(image_path),
                "local_path": image_path,
                "status": "labeled",
                "file_available": True,
            }
        ]
        self.annotations = {
            101: [
                {
                    "annotation_type": "detection",
                    "label": "general_object",
                    "box": [0.1, 0.2, 0.7, 0.8],
                }
            ]
        }

    def get_all_images(self, include_missing=True):
        return list(self.images)

    def get_annotations_for_image(self, image_id):
        return list(self.annotations.get(image_id, []))

    def get_system_status(self, key):
        return self.status.get(key)

    def set_system_status(self, key, value):
        self.status[key] = value


class FakeDatasetExporter:
    def __init__(self, config, db):
        self.config = config
        self.db = db

    def export_dataset(self, format_type):
        export_dir = self.config.get("storage.export_dir")
        os.makedirs(export_dir, exist_ok=True)
        zip_path = os.path.join(export_dir, f"{format_type}_current_dataset.zip")
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("dataset.txt", "fake dataset payload")
        return zip_path


class CorruptDatasetExporter(FakeDatasetExporter):
    def export_dataset(self, format_type):
        export_dir = self.config.get("storage.export_dir")
        os.makedirs(export_dir, exist_ok=True)
        zip_path = os.path.join(export_dir, f"{format_type}_corrupt.zip")
        with open(zip_path, "wb") as package_file:
            package_file.write(b"not a zip archive")
        return zip_path


def test_current_dataset_version_endpoint_exports_and_lists_version(tmp_path, monkeypatch):
    image_path = tmp_path / "current_dataset_sample.jpg"
    image_path.write_bytes(b"image bytes")

    monkeypatch.setattr(
        "src.integration.dataset_version.DatasetExporter",
        FakeDatasetExporter,
        raising=False,
    )

    app = FastAPI()
    app.state.config = FakeConfig(tmp_path)
    app.state.db = CurrentDatasetFakeDB(str(image_path))
    app.include_router(integration_router, prefix="/api")
    client = TestClient(app)

    response = client.post(
        "/api/integration/dataset-versions/from-current-dataset",
        json={
            "name": "current-labels-yolo-v1",
            "description": "Snapshot from the current labeled workspace.",
            "export_format": "yolo",
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["name"] == "current-labels-yolo-v1"
    assert payload["source_type"] == "current_dataset"
    assert payload["summary"]["sample_count"] == 1
    assert payload["summary"]["export_format"] == "yolo"
    assert payload["training_ready"] is True
    assert payload["readiness"]["package_verified"] is True
    verification = payload["artifacts"]["export"]["verification"]
    assert verification["valid"] is True
    assert verification["format"] == "yolo"
    assert len(verification["sha256"]) == 64
    assert payload["samples"][0]["image_id"] == 101
    assert payload["samples"][0]["annotation_count"] == 1
    assert payload["samples"][0]["labels"] == ["general_object"]
    assert os.path.exists(payload["artifacts"]["export"]["path"])
    assert os.path.exists(payload["version_path"])

    stored = json.loads(app.state.db.get_system_status(f"dataset_version_{payload['version_id']}"))
    assert stored["version_id"] == payload["version_id"]

    list_response = client.get("/api/integration/dataset-versions")
    assert list_response.status_code == 200
    assert any(item["version_id"] == payload["version_id"] for item in list_response.json())


def test_current_dataset_version_blocks_corrupt_export_package(tmp_path, monkeypatch):
    image_path = tmp_path / "corrupt_export_sample.jpg"
    image_path.write_bytes(b"image bytes")
    monkeypatch.setattr(
        "src.integration.dataset_version.DatasetExporter",
        CorruptDatasetExporter,
        raising=False,
    )

    app = FastAPI()
    app.state.config = FakeConfig(tmp_path)
    app.state.db = CurrentDatasetFakeDB(str(image_path))
    app.include_router(integration_router, prefix="/api")
    client = TestClient(app)

    response = client.post(
        "/api/integration/dataset-versions/from-current-dataset",
        json={
            "name": "corrupt-yolo-version",
            "description": "Package verification must block handoff.",
            "export_format": "yolo",
        },
    )

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["training_ready"] is False
    assert payload["status"] == "not_ready"
    assert payload["readiness"]["package_verified"] is False
    assert any("验收" in blocker for blocker in payload["readiness"]["blockers"])
    verification = payload["artifacts"]["export"]["verification"]
    assert verification["valid"] is False
    assert {error["code"] for error in verification["errors"]} == {"invalid_zip"}


def test_dataset_version_training_summary_explains_readiness_and_composition(tmp_path):
    export_path = tmp_path / "exports" / "ready_dataset.zip"
    export_path.parent.mkdir(parents=True, exist_ok=True)
    export_path.write_bytes(b"zip")

    version_id = "ds_summary_ready"
    app = FastAPI()
    app.state.config = FakeConfig(tmp_path)
    app.state.db = CurrentDatasetFakeDB(str(tmp_path / "unused.jpg"))
    app.state.db.set_system_status(
        f"dataset_version_{version_id}",
        json.dumps(
            {
                "version_id": version_id,
                "name": "summary-ready-version",
                "description": "A reusable training snapshot.",
                "source_type": "current_dataset",
                "status": "ready",
                "training_ready": True,
                "created_at": "2026-06-18T00:00:00+00:00",
                "summary": {"sample_count": 2, "export_format": "webdataset"},
                "readiness": {
                    "training_ready": True,
                    "sample_count": 2,
                    "min_samples": 1,
                    "blockers": [],
                },
                "samples": [
                    {
                        "image_id": 1,
                        "annotation_count": 2,
                        "labels": ["car", "road"],
                        "annotation_types": ["detection", "segmentation"],
                        "annotations": [
                            {"annotation_type": "detection", "label": "car"},
                            {"annotation_type": "segmentation", "label": "road"},
                        ],
                    },
                    {
                        "image_id": 2,
                        "annotation_count": 1,
                        "labels": ["car"],
                        "annotation_types": ["classification"],
                        "annotations": [
                            {"annotation_type": "classification", "label": "car"},
                        ],
                    },
                ],
                "artifacts": {
                    "export": {
                        "format": "webdataset",
                        "path": str(export_path),
                        "filename": "ready_dataset.zip",
                    }
                },
            },
            ensure_ascii=False,
        ),
    )
    app.include_router(integration_router, prefix="/api")
    client = TestClient(app)

    response = client.get(f"/api/integration/dataset-versions/{version_id}/training-summary")

    assert response.status_code == 200
    payload = response.json()
    assert payload["version_id"] == version_id
    assert payload["name"] == "summary-ready-version"
    assert payload["source_type"] == "current_dataset"
    assert payload["training_ready"] is True
    assert payload["sample_count"] == 2
    assert payload["annotation_count"] == 3
    assert payload["export_format"] == "webdataset"
    assert payload["label_distribution"] == {"car": 2, "road": 1}
    assert payload["annotation_type_distribution"] == {
        "classification": 1,
        "detection": 1,
        "segmentation": 1,
    }
    assert payload["export_artifact"]["exists"] is True
    assert payload["readiness"]["blockers"] == []


def test_current_dataset_version_writes_training_handoff_manifest(tmp_path, monkeypatch):
    image_path = tmp_path / "handoff_sample.jpg"
    image_path.write_bytes(b"image bytes")

    monkeypatch.setattr(
        "src.integration.dataset_version.DatasetExporter",
        FakeDatasetExporter,
        raising=False,
    )

    app = FastAPI()
    app.state.config = FakeConfig(tmp_path)
    app.state.db = CurrentDatasetFakeDB(str(image_path))
    app.include_router(integration_router, prefix="/api")
    client = TestClient(app)

    response = client.post(
        "/api/integration/dataset-versions/from-current-dataset",
        json={
            "name": "handoff-yolo-v1",
            "description": "Frozen dataset version for external training handoff.",
            "export_format": "yolo",
        },
    )

    assert response.status_code == 200
    payload = response.json()
    handoff = payload["artifacts"]["handoff"]
    assert handoff["schema_version"] == "1.0"
    assert handoff["filename"].endswith(".handoff.json")
    assert os.path.exists(handoff["path"])

    with open(handoff["path"], encoding="utf-8") as handoff_file:
        handoff_payload = json.load(handoff_file)

    assert handoff_payload["version_id"] == payload["version_id"]
    assert handoff_payload["source_type"] == "current_dataset"
    assert handoff_payload["training_ready"] is True
    assert handoff_payload["workspace_id"] is None
    assert handoff_payload["summary"]["sample_count"] == 1
    assert handoff_payload["summary"]["export_format"] == "yolo"
    assert handoff_payload["export"]["format"] == "yolo"
    assert handoff_payload["export"]["verification"]["valid"] is True
    assert len(handoff_payload["export"]["sha256"]) == 64
    assert handoff_payload["samples"] == [
        {
            "sample_key": "image:101",
            "asset_id": None,
            "image_id": 101,
            "modality": "image",
            "annotation_count": 1,
            "annotation_types": ["detection"],
            "labels": ["general_object"],
            "lineage": {},
        }
    ]

    summary_response = client.get(
        f"/api/integration/dataset-versions/{payload['version_id']}/training-summary"
    )
    assert summary_response.status_code == 200
    summary = summary_response.json()
    assert summary["handoff_artifact"]["exists"] is True
    assert summary["handoff_artifact"]["path"] == handoff["path"]


def test_dataset_version_lineage_summary_traces_pipeline_without_prompt_leak(tmp_path):
    export_path = tmp_path / "exports" / "pipeline_dataset.zip"
    export_path.parent.mkdir(parents=True, exist_ok=True)
    export_path.write_bytes(b"zip")
    manifest_path = tmp_path / "manifests" / "pipeline-task.json"
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text("{}", encoding="utf-8")

    version_id = "ds_pipeline_lineage"
    task_id = "pipeline-task"
    db = CurrentDatasetFakeDB(str(tmp_path / "unused.jpg"))
    db.set_system_status(
        f"pipeline_manifest_{task_id}",
        json.dumps(
            {
                "task_id": task_id,
                "status": "completed",
                "created_at": "2026-06-18T01:00:00+00:00",
                "updated_at": "2026-06-18T01:10:00+00:00",
                "manifest_path": str(manifest_path),
                "source": {
                    "url": "https://example.com/general-dataset",
                    "media_type": "image",
                },
                "request": {
                    "max_count": 12,
                    "pipeline_configs": [{"id": "normalize", "type": "histogram"}],
                    "prelabel": {
                        "task_type": "caption",
                        "prompt": "SECRET_PROMPT_SHOULD_NOT_LEAK",
                        "has_prompt": True,
                    },
                    "export_format": "coco",
                },
                "stages": [
                    {"name": "crawl", "status": "completed", "progress": 20, "message": "crawled"},
                    {"name": "processing", "status": "completed", "progress": 70, "message": "processed"},
                    {"name": "prelabel", "status": "completed", "progress": 80, "message": "prelabeled"},
                    {"name": "export", "status": "completed", "progress": 95, "message": "exported"},
                ],
                "samples": [
                    {
                        "image_id": 1,
                        "status": "labeled",
                        "annotation_count": 1,
                        "annotations": [
                            {"annotation_type": "caption", "label": "caption"}
                        ],
                    }
                ],
                "artifacts": {
                    "raw_assets": [{"media_type": "image", "path": str(tmp_path / "raw.jpg")}],
                    "export": {"format": "coco", "path": str(export_path)},
                },
                "summary": {
                    "saved_count": 1,
                    "prelabel_count": 1,
                    "export_format": "coco",
                },
            },
            ensure_ascii=False,
        ),
    )
    db.set_system_status(
        f"dataset_version_{version_id}",
        json.dumps(
            {
                "version_id": version_id,
                "name": "pipeline lineage version",
                "description": "Traceable pipeline snapshot.",
                "status": "ready",
                "training_ready": True,
                "source_task_id": task_id,
                "source_manifest_key": f"pipeline_manifest_{task_id}",
                "created_at": "2026-06-18T01:12:00+00:00",
                "updated_at": "2026-06-18T01:12:00+00:00",
                "summary": {
                    "sample_count": 1,
                    "prelabel_count": 1,
                    "export_format": "coco",
                },
                "readiness": {
                    "training_ready": True,
                    "sample_count": 1,
                    "min_samples": 1,
                    "blockers": [],
                },
                "samples": [
                    {
                        "image_id": 1,
                        "annotation_count": 1,
                        "labels": ["caption"],
                        "annotation_types": ["caption"],
                    }
                ],
                "artifacts": {
                    "export": {"format": "coco", "path": str(export_path)}
                },
                "version_path": str(tmp_path / "versions" / f"{version_id}.json"),
            },
            ensure_ascii=False,
        ),
    )

    app = FastAPI()
    app.state.config = FakeConfig(tmp_path)
    app.state.db = db
    app.include_router(integration_router, prefix="/api")
    client = TestClient(app)

    response = client.get(f"/api/integration/dataset-versions/{version_id}/lineage-summary")

    assert response.status_code == 200
    payload = response.json()
    assert payload["version_id"] == version_id
    assert payload["source"]["type"] == "pipeline"
    assert payload["source"]["task_id"] == task_id
    assert payload["source"]["media_type"] == "image"
    assert payload["source"]["url"] == "https://example.com/general-dataset"
    assert payload["request"]["max_count"] == 12
    assert payload["request"]["pipeline_operator_count"] == 1
    assert payload["request"]["prelabel"]["has_prompt"] is True
    assert "prompt" not in payload["request"]["prelabel"]
    assert payload["summary"]["sample_count"] == 1
    assert payload["summary"]["annotation_count"] == 1
    assert payload["summary"]["export_format"] == "coco"
    assert payload["artifacts"]["export"]["exists"] is True
    assert payload["artifacts"]["manifest"]["available"] is True
    assert {"crawl", "processing", "prelabel", "export", "dataset_version", "training_readiness"}.issubset(
        {stage["key"] for stage in payload["stages"]}
    )
    assert "SECRET_PROMPT_SHOULD_NOT_LEAK" not in json.dumps(payload, ensure_ascii=False)


def test_dataset_version_lineage_summary_describes_current_dataset_snapshots(tmp_path):
    export_path = tmp_path / "exports" / "current_dataset.zip"
    export_path.parent.mkdir(parents=True, exist_ok=True)
    export_path.write_bytes(b"zip")

    version_id = "ds_current_lineage"
    app = FastAPI()
    app.state.config = FakeConfig(tmp_path)
    app.state.db = CurrentDatasetFakeDB(str(tmp_path / "unused.jpg"))
    app.state.db.set_system_status(
        f"dataset_version_{version_id}",
        json.dumps(
            {
                "version_id": version_id,
                "name": "current lineage version",
                "source_type": "current_dataset",
                "status": "ready",
                "training_ready": True,
                "created_at": "2026-06-18T02:00:00+00:00",
                "summary": {"sample_count": 2, "prelabel_count": 0, "export_format": "yolo"},
                "readiness": {"training_ready": True, "sample_count": 2, "min_samples": 1, "blockers": []},
                "samples": [
                    {"image_id": 1, "annotation_count": 1, "labels": ["car"], "annotation_types": ["detection"]},
                    {"image_id": 2, "annotation_count": 1, "labels": ["road"], "annotation_types": ["segmentation"]},
                ],
                "artifacts": {"export": {"format": "yolo", "path": str(export_path)}},
            },
            ensure_ascii=False,
        ),
    )
    app.include_router(integration_router, prefix="/api")
    client = TestClient(app)

    response = client.get(f"/api/integration/dataset-versions/{version_id}/lineage-summary")

    assert response.status_code == 200
    payload = response.json()
    assert payload["source"]["type"] == "current_dataset"
    assert payload["artifacts"]["manifest"]["available"] is False
    assert payload["summary"]["annotation_count"] == 2
    assert {"current_dataset", "export", "dataset_version", "training_readiness"}.issubset(
        {stage["key"] for stage in payload["stages"]}
    )
