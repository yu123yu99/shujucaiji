from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api.routes import router as api_router
from src.db.db_manager import DBManager


class StorageIntegrityTestConfig:
    def __init__(self, tmp_path: Path):
        self.values = {
            "server.auth.enabled": False,
            "database.db_type": "sqlite",
            "database.sqlite_path": str(tmp_path / "storage-integrity.db"),
            "database.journal_mode": "OFF",
            "database.sqlite_journal_fallback_mode": "OFF",
            "assets.supported_modalities": [
                "image",
                "video",
                "audio",
                "text",
                "pointcloud",
                "table",
                "document",
                "binary",
            ],
            "assets.supported_source_types": [
                "external",
                "upload",
                "crawler",
                "processor",
                "import",
                "sensor",
            ],
            "assets.default_source_type": "external",
            "assets.allowed_statuses": [
                "collected",
                "processing",
                "ready",
                "annotating",
                "labeled",
                "exported",
                "failed",
                "archived",
            ],
            "assets.default_status": "collected",
            "assets.annotated_status": "labeled",
            "assets.annotation_complete_statuses": ["labeled", "exported"],
            "assets.supported_lifecycle_stages": [
                "collection",
                "processing",
                "annotation",
                "dataset_versions",
                "training_prep",
                "failed",
                "archived",
            ],
            "assets.default_lifecycle_stage": "collection",
            "assets.lifecycle_stage_by_status": {
                "collected": "collection",
                "processing": "processing",
                "ready": "annotation",
                "annotating": "annotation",
                "labeled": "dataset_versions",
                "exported": "training_prep",
                "failed": "failed",
                "archived": "archived",
            },
            "assets.default_list_limit": 50,
            "assets.max_list_limit": 200,
            "assets.max_metadata_bytes": 4096,
            "assets.max_annotation_payload_bytes": 8192,
            "storage.integrity.batch_size": 2,
            "storage.integrity.snapshot_ttl_seconds": 3600,
            "storage.integrity.max_run_seconds": 300,
            "storage.integrity.issue_limit": 25,
            "storage.integrity.auto_refresh": True,
            "storage.integrity.prefer_celery": False,
            "storage.integrity.auto_refresh_on_empty": True,
            "storage.integrity.sources": ["generic", "image", "video"],
            "storage.dataset_version_dir": str(tmp_path / "dataset_versions"),
            "dataset_versions.training_ready_min_samples": 1,
            "dataset_versions.status_key_prefix": "dataset_version_",
            "active_learning.drift_confidence_threshold": 0.5,
        }

    def get(self, key, default=None):
        return self.values.get(key, default)


@pytest.fixture
def integrity_client(tmp_path):
    config = StorageIntegrityTestConfig(tmp_path)
    db = DBManager(config)
    app = FastAPI()
    app.state.config = config
    app.state.db = db
    app.include_router(api_router, prefix="/api")

    with TestClient(app) as client:
        yield client, db

    db.Session.remove()
    db.engine.dispose()


def _register_generic_asset(client, *, name: str, uri: str, modality: str = "text"):
    response = client.post(
        "/api/assets",
        json={
            "name": name,
            "uri": uri,
            "modality": modality,
            "source_type": "external",
            "metadata": {},
        },
    )
    assert response.status_code == 201
    return response.json()


def test_manual_storage_integrity_scan_persists_one_unified_snapshot(
    integrity_client,
    tmp_path,
):
    client, db = integrity_client
    available_path = tmp_path / "available.txt"
    available_path.write_text("ready", encoding="utf-8")
    missing_path = tmp_path / "missing.txt"
    image_path = tmp_path / "legacy-image.jpg"
    image_path.write_bytes(b"image")
    video_path = tmp_path / "missing-video.mp4"

    available_asset = _register_generic_asset(
        client,
        name=available_path.name,
        uri=str(available_path),
    )
    missing_asset = _register_generic_asset(
        client,
        name=missing_path.name,
        uri=str(missing_path),
    )
    external_asset = _register_generic_asset(
        client,
        name="remote.wav",
        uri="s3://datasets/remote.wav",
        modality="audio",
    )
    image_id = db.add_image(image_path.name, str(image_path))
    db.add_video_task("missing-video", str(video_path))

    response = client.post("/api/assets/storage-integrity/scans")

    assert response.status_code == 202
    created = response.json()
    assert created["scan_id"]
    assert created["trigger"] == "manual"

    status_response = client.get("/api/assets/storage-integrity/status")
    assert status_response.status_code == 200
    status = status_response.json()
    assert status["latest_scan"]["status"] == "completed"
    assert status["snapshot"]["stale"] is False
    assert status["snapshot"]["total_count"] == 5
    assert status["snapshot"]["processed_count"] == 5
    assert status["snapshot"]["storage_state_distribution"] == {
        "available": 2,
        "external": 1,
        "missing": 2,
    }
    assert status["snapshot"]["missing_file_count"] == 2
    assert status["snapshot"]["file_backed_asset_count"] == 4
    assert status["snapshot"]["data_quality_status"] == "attention"
    assert status["snapshot"]["checked_at"]

    issues_response = client.get("/api/assets/storage-integrity/issues")
    assert issues_response.status_code == 200
    issues = issues_response.json()
    assert issues["total"] == 2
    assert {item["asset_id"] for item in issues["items"]} == {
        missing_asset["asset_id"],
        "video:missing-video",
    }
    assert all(item["storage_state"] == "missing" for item in issues["items"])
    assert available_asset["asset_id"] not in {
        item["asset_id"] for item in issues["items"]
    }
    assert external_asset["asset_id"] not in {
        item["asset_id"] for item in issues["items"]
    }
    assert f"image:{image_id}" not in {item["asset_id"] for item in issues["items"]}


def test_catalog_summary_reads_persisted_snapshot_without_rechecking_files(
    integrity_client,
    tmp_path,
    monkeypatch,
):
    client, db = integrity_client
    missing_path = tmp_path / "missing-after-scan.txt"
    _register_generic_asset(
        client,
        name=missing_path.name,
        uri=str(missing_path),
    )
    assert client.post("/api/assets/storage-integrity/scans").status_code == 202

    def fail_if_assets_are_reloaded(*_args, **_kwargs):
        raise AssertionError("catalog summary must read aggregate database snapshots")

    monkeypatch.setattr(
        "src.assets.catalog.AssetCatalogService._load_legacy_assets",
        fail_if_assets_are_reloaded,
    )
    monkeypatch.setattr(
        "src.db.repositories.asset_repo.AssetRepository._serialize_asset",
        fail_if_assets_are_reloaded,
    )

    response = client.get("/api/assets/summary?include_legacy=true")

    assert response.status_code == 200
    summary = response.json()
    assert summary["missing_file_count"] == 1
    assert summary["storage_integrity"]["stale"] is False
    assert summary["storage_integrity"]["latest_scan"]["status"] == "completed"


def test_stale_snapshot_is_returned_and_auto_refresh_is_scheduled(
    integrity_client,
    tmp_path,
):
    client, _db = integrity_client
    first_path = tmp_path / "first.txt"
    first_path.write_text("first", encoding="utf-8")
    _register_generic_asset(client, name=first_path.name, uri=str(first_path))
    assert client.post("/api/assets/storage-integrity/scans").status_code == 202

    second_path = tmp_path / "second.txt"
    second_path.write_text("second", encoding="utf-8")
    _register_generic_asset(client, name=second_path.name, uri=str(second_path))

    stale_response = client.get("/api/assets/summary?include_legacy=true")

    assert stale_response.status_code == 200
    stale_summary = stale_response.json()
    assert stale_summary["storage_integrity"]["stale"] is True
    assert stale_summary["storage_integrity"]["refresh_scheduled"] is True
    assert stale_summary["total"] == 2

    refreshed_status = client.get("/api/assets/storage-integrity/status").json()
    assert refreshed_status["latest_scan"]["status"] == "completed"
    assert refreshed_status["snapshot"]["stale"] is False
    assert refreshed_status["snapshot"]["total_count"] == 2


def test_concurrent_manual_scan_request_reuses_active_job(integrity_client, monkeypatch):
    client, db = integrity_client
    active = db.create_storage_integrity_scan(
        trigger="manual",
        source_revision="fixture-revision",
    )

    response = client.post("/api/assets/storage-integrity/scans")

    assert response.status_code == 202
    assert response.json()["scan_id"] == active["scan_id"]
    assert response.json()["reused"] is True


def test_workspace_lifecycle_exposes_integrity_freshness_and_progress(
    integrity_client,
    tmp_path,
    monkeypatch,
):
    client, db = integrity_client
    missing_path = tmp_path / "workspace-missing.txt"
    _register_generic_asset(
        client,
        name=missing_path.name,
        uri=str(missing_path),
    )
    assert client.post("/api/assets/storage-integrity/scans").status_code == 202

    def fail_if_workspace_loads_every_legacy_record(*_args, **_kwargs):
        raise AssertionError(
            "workspace summary must use aggregate queries instead of loading every record"
        )

    monkeypatch.setattr(
        db,
        "get_all_images",
        fail_if_workspace_loads_every_legacy_record,
    )
    monkeypatch.setattr(
        db,
        "get_all_video_tasks",
        fail_if_workspace_loads_every_legacy_record,
    )

    response = client.get("/api/integration/workspace-lifecycle/summary")

    assert response.status_code == 200
    payload = response.json()
    data_quality = {
        stage["key"]: stage for stage in payload["stages"]
    }["data_quality"]
    assert data_quality["status"] == "attention"
    assert data_quality["metrics"]["missing_file_count"] == 1
    assert data_quality["metrics"]["scan_status"] == "completed"
    assert data_quality["metrics"]["scan_progress_percent"] == 100
    assert data_quality["metrics"]["snapshot_stale"] is False
    assert data_quality["metrics"]["checked_at"]
    assert payload["summary"]["storage_integrity"]["stale"] is False
    assert payload["next_actions"][0]["key"] == "repair_missing_files"


def test_inaccessible_storage_is_reported_as_a_blocking_repair_action(
    integrity_client,
    tmp_path,
    monkeypatch,
):
    client, _db = integrity_client
    protected_path = tmp_path / "protected.bin"
    _register_generic_asset(
        client,
        name=protected_path.name,
        uri=str(protected_path),
        modality="binary",
    )

    def raise_access_error(_uri, **_kwargs):
        raise OSError("access denied")

    monkeypatch.setattr(
        "src.assets.storage_integrity.evaluate_storage_quality",
        raise_access_error,
    )

    assert client.post("/api/assets/storage-integrity/scans").status_code == 202

    status = client.get("/api/assets/storage-integrity/status").json()
    assert status["snapshot"]["inaccessible_file_count"] == 1
    assert status["snapshot"]["data_quality_status"] == "attention"

    workspace = client.get(
        "/api/integration/workspace-lifecycle/summary"
    ).json()
    assert workspace["summary"]["inaccessible_file_count"] == 1
    assert workspace["next_actions"][0]["key"] == "repair_missing_files"
