import json

from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api.routes.integration import router as integration_router


class FakeConfig:
    def __init__(self, tmp_path):
        self.values = {
            "storage.dataset_version_dir": str(tmp_path / "dataset_versions"),
            "dataset_versions.training_ready_min_samples": 1,
            "dataset_versions.status_key_prefix": "dataset_version_",
            "training_preparation.ready_action.key": "handoff_training_package",
            "training_preparation.ready_action.label": "交付训练数据包",
            "training_preparation.ready_action.description": (
                "已有可复用数据集版本满足训练准备条件，可交付给外部训练流程。"
            ),
            "workflow.next_actions": {
                "collect_data": {
                    "target_tab": "crawler",
                    "target_section": "crawl_jobs",
                    "cta_label": "前往采集",
                },
                "repair_missing_files": {
                    "target_tab": "archive",
                    "target_section": "storage_hygiene",
                    "cta_label": "检查存储问题",
                },
                "annotate_data": {
                    "target_tab": "labeler",
                    "target_section": "annotation_workspace",
                    "cta_label": "Annotate now",
                },
                "create_dataset_version": {
                    "target_tab": "model",
                    "target_section": "dataset_versions",
                    "cta_label": "前往版本固化",
                },
                "handoff_training_package": {
                    "target_tab": "model",
                    "target_section": "dataset_versions",
                    "cta_label": "查看可交付版本",
                },
            },
            "workflow.progress.stage_order": [
                "collection",
                "data_quality",
                "processing",
                "annotation",
                "dataset_versions",
                "exports",
                "training_prep",
            ],
            "workflow.progress.stage_labels": {
                "collection": "Collect",
                "data_quality": "Quality",
                "processing": "Process",
                "annotation": "Annotate",
                "dataset_versions": "Version",
                "exports": "Export",
                "training_prep": "Training prep",
            },
            "workflow.progress.complete_statuses": ["ready"],
            "workflow.progress.blocking_statuses": ["attention", "blocked"],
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
        }

    def get(self, key, default=None):
        return self.values.get(key, default)


class WorkspaceLifecycleFakeDB:
    def __init__(self, images=None, video_tasks=None, generic_summary=None):
        self.status = {}
        self.images = list(images or [])
        self.video_tasks = list(video_tasks or [])
        self.generic_summary = generic_summary or {
            "total": 0,
            "modality_distribution": {},
            "status_distribution": {},
            "storage_state_distribution": {},
            "missing_file_count": 0,
            "file_backed_asset_count": 0,
            "data_quality_status": "empty",
        }

    def get_all_images(self, include_missing=True):
        return list(self.images)

    def get_all_video_tasks(self):
        return list(self.video_tasks)

    def summarize_assets(self):
        return dict(self.generic_summary)

    def get_system_status(self, key):
        return self.status.get(key)

    def set_system_status(self, key, value):
        self.status[key] = value


def _client(tmp_path, db):
    app = FastAPI()
    app.state.config = FakeConfig(tmp_path)
    app.state.db = db
    app.include_router(integration_router, prefix="/api")
    return TestClient(app)


def _workflow_progress_by_key(payload):
    progress = payload["workflow_progress"]
    return progress, {stage["key"]: stage for stage in progress["stages"]}


def test_workspace_lifecycle_summary_rolls_up_pipeline_stages(tmp_path):
    export_path = tmp_path / "exports" / "ready.zip"
    export_path.parent.mkdir(parents=True, exist_ok=True)
    export_path.write_bytes(b"zip")
    for filename in ("labeled.jpg", "unlabeled.jpg", "processing.jpg", "sample.mp4"):
        (tmp_path / filename).write_bytes(b"fixture")
    db = WorkspaceLifecycleFakeDB(
        images=[
            {"id": 1, "status": "labeled", "local_path": str(tmp_path / "labeled.jpg")},
            {"id": 2, "status": "unlabeled", "local_path": str(tmp_path / "unlabeled.jpg")},
            {"id": 3, "status": "processing", "local_path": str(tmp_path / "processing.jpg")},
        ],
        video_tasks=[
            {"task_id": "video-1", "status": "completed", "video_path": str(tmp_path / "sample.mp4")}
        ],
    )
    db.set_system_status(
        "dataset_version_ds_ready",
        json.dumps(
            {
                "version_id": "ds_ready",
                "name": "ready version",
                "training_ready": True,
                "status": "ready",
                "created_at": "2026-06-18T00:00:00+00:00",
                "summary": {"sample_count": 2, "export_format": "coco"},
                "readiness": {"training_ready": True, "sample_count": 2, "blockers": []},
                "artifacts": {"export": {"format": "coco", "path": str(export_path)}},
            },
            ensure_ascii=False,
        ),
    )
    db.set_system_status(
        "dataset_version_ds_blocked",
        json.dumps(
            {
                "version_id": "ds_blocked",
                "name": "blocked version",
                "training_ready": False,
                "status": "not_ready",
                "created_at": "2026-06-18T01:00:00+00:00",
                "summary": {"sample_count": 0, "export_format": "yolo"},
                "readiness": {"training_ready": False, "sample_count": 0, "blockers": ["empty"]},
                "artifacts": {"export": {"format": "yolo", "path": str(tmp_path / "missing.zip")}},
            },
            ensure_ascii=False,
        ),
    )

    response = _client(tmp_path, db).get("/api/integration/workspace-lifecycle/summary")

    assert response.status_code == 200
    payload = response.json()
    stages = {stage["key"]: stage for stage in payload["stages"]}
    assert set(stages) == {
        "collection",
        "data_quality",
        "processing",
        "annotation",
        "dataset_versions",
        "exports",
        "training_prep",
    }
    assert stages["collection"]["metrics"]["image_count"] == 3
    assert stages["collection"]["metrics"]["video_task_count"] == 1
    assert stages["data_quality"]["status"] == "ready"
    assert stages["data_quality"]["metrics"]["missing_file_count"] == 0
    assert stages["processing"]["metrics"]["processing_image_count"] == 1
    assert stages["annotation"]["metrics"]["labeled_image_count"] == 1
    assert stages["annotation"]["metrics"]["coverage_percent"] == 33
    assert stages["dataset_versions"]["metrics"]["ready_count"] == 1
    assert stages["exports"]["metrics"]["existing_count"] == 1
    assert stages["training_prep"]["metrics"]["ready_training_input_count"] == 1
    assert payload["summary"]["ready_for_training"] is True
    assert payload["summary"]["total_assets"] == 4
    assert payload["next_actions"][0]["key"] == "handoff_training_package"
    assert payload["next_actions"][0]["label"] == "交付训练数据包"
    assert payload["next_actions"][0]["target_tab"] == "model"
    assert payload["next_actions"][0]["target_section"] == "dataset_versions"
    assert payload["next_actions"][0]["cta_label"] == "查看可交付版本"
    assert payload["latest_dataset_version"]["version_id"] == "ds_blocked"
    progress = payload["workflow_progress"]
    assert progress["stage_order"] == [
        "collection",
        "data_quality",
        "processing",
        "annotation",
        "dataset_versions",
        "exports",
        "training_prep",
    ]
    assert progress["completion_percent"] == 29
    assert progress["completed_stage_count"] == 2
    assert progress["total_stage_count"] == 7
    assert progress["current_stage_key"] == "processing"
    assert progress["current_stage_label"] == "Process"
    assert progress["ready_for_training_handoff"] is True
    assert progress["next_action"]["key"] == "handoff_training_package"
    progress_stages = {stage["key"]: stage for stage in progress["stages"]}
    assert progress_stages["collection"]["label"] == "Collect"
    assert progress_stages["collection"]["complete"] is True
    assert progress_stages["processing"]["current"] is True
    assert progress_stages["processing"]["blocked"] is False
    assert progress_stages["training_prep"]["intrinsic_complete"] is True
    assert progress_stages["training_prep"]["complete"] is False


def test_workspace_lifecycle_summary_guides_empty_workspaces_to_collection(tmp_path):
    response = _client(tmp_path, WorkspaceLifecycleFakeDB()).get(
        "/api/integration/workspace-lifecycle/summary"
    )

    assert response.status_code == 200
    payload = response.json()
    stages = {stage["key"]: stage for stage in payload["stages"]}
    assert stages["collection"]["status"] == "empty"
    assert stages["data_quality"]["status"] == "empty"
    assert stages["annotation"]["status"] == "empty"
    assert payload["summary"]["ready_for_training"] is False
    assert payload["next_actions"][0]["key"] == "collect_data"
    assert payload["next_actions"][0]["target_tab"] == "crawler"
    assert payload["next_actions"][0]["target_section"] == "crawl_jobs"
    assert payload["next_actions"][0]["cta_label"] == "前往采集"
    progress, progress_stages = _workflow_progress_by_key(payload)
    assert progress["completion_percent"] == 0
    assert progress["current_stage_key"] == "collection"
    assert progress["current_stage_label"] == "Collect"
    assert progress["ready_for_training_handoff"] is False
    assert progress["next_action"]["key"] == "collect_data"
    assert progress_stages["collection"]["current"] is True
    assert progress_stages["collection"]["complete"] is False
    assert progress_stages["data_quality"]["locked_by_prior_stage"] is True


def test_workspace_lifecycle_summary_guides_unannotated_assets_to_annotation(tmp_path):
    db = WorkspaceLifecycleFakeDB(
        generic_summary={
            "total": 1,
            "generic_count": 1,
            "modality_distribution": {"text": 1},
            "status_distribution": {"collected": 1},
            "lifecycle_stage_distribution": {"collection": 1},
            "storage_state_distribution": {"available": 1},
            "missing_file_count": 0,
            "inaccessible_file_count": 0,
            "file_backed_asset_count": 1,
            "data_quality_status": "ready",
        },
    )

    response = _client(tmp_path, db).get("/api/integration/workspace-lifecycle/summary")

    assert response.status_code == 200
    payload = response.json()
    stages = {stage["key"]: stage for stage in payload["stages"]}
    assert stages["collection"]["status"] == "ready"
    assert stages["data_quality"]["status"] == "ready"
    assert stages["processing"]["status"] == "ready"
    assert stages["annotation"]["status"] == "attention"
    assert payload["next_actions"][0]["key"] == "annotate_data"
    assert payload["next_actions"][0]["target_tab"] == "labeler"
    assert payload["next_actions"][0]["target_section"] == "annotation_workspace"
    progress, progress_stages = _workflow_progress_by_key(payload)
    assert progress["completion_percent"] == 43
    assert progress["completed_stage_count"] == 3
    assert progress["current_stage_key"] == "annotation"
    assert progress["current_stage_label"] == "Annotate"
    assert progress["next_action"]["key"] == "annotate_data"
    assert progress_stages["annotation"]["current"] is True
    assert progress_stages["annotation"]["blocked"] is True
    assert progress_stages["dataset_versions"]["locked_by_prior_stage"] is True


def test_workspace_lifecycle_summary_guides_labeled_assets_to_dataset_version(tmp_path):
    db = WorkspaceLifecycleFakeDB(
        generic_summary={
            "total": 1,
            "generic_count": 1,
            "annotated_count": 1,
            "modality_distribution": {"image": 1},
            "status_distribution": {"labeled": 1},
            "lifecycle_stage_distribution": {"dataset_versions": 1},
            "storage_state_distribution": {"available": 1},
            "missing_file_count": 0,
            "inaccessible_file_count": 0,
            "file_backed_asset_count": 1,
            "data_quality_status": "ready",
        },
    )

    response = _client(tmp_path, db).get("/api/integration/workspace-lifecycle/summary")

    assert response.status_code == 200
    payload = response.json()
    stages = {stage["key"]: stage for stage in payload["stages"]}
    assert stages["annotation"]["status"] == "ready"
    assert stages["dataset_versions"]["status"] == "empty"
    assert payload["next_actions"][0]["key"] == "create_dataset_version"
    assert payload["next_actions"][0]["target_tab"] == "model"
    assert payload["next_actions"][0]["target_section"] == "dataset_versions"
    progress, progress_stages = _workflow_progress_by_key(payload)
    assert progress["completion_percent"] == 57
    assert progress["completed_stage_count"] == 4
    assert progress["current_stage_key"] == "dataset_versions"
    assert progress["current_stage_label"] == "Version"
    assert progress["next_action"]["key"] == "create_dataset_version"
    assert progress_stages["annotation"]["complete"] is True
    assert progress_stages["dataset_versions"]["current"] is True
    assert progress_stages["exports"]["locked_by_prior_stage"] is True


def test_workspace_lifecycle_summary_includes_generic_asset_modalities(tmp_path):
    db = WorkspaceLifecycleFakeDB(
        images=[{"id": 1, "status": "unlabeled", "local_path": str(tmp_path / "a.jpg")}],
        video_tasks=[{"task_id": "video-1", "status": "completed"}],
        generic_summary={
            "total": 2,
            "modality_distribution": {"audio": 1, "text": 1},
            "status_distribution": {"collected": 2},
        },
    )

    response = _client(tmp_path, db).get("/api/integration/workspace-lifecycle/summary")

    assert response.status_code == 200
    payload = response.json()
    collection = next(stage for stage in payload["stages"] if stage["key"] == "collection")
    assert payload["summary"]["total_assets"] == 4
    assert payload["summary"]["modality_distribution"] == {
        "audio": 1,
        "image": 1,
        "text": 1,
        "video": 1,
    }
    assert collection["metrics"]["modality_count"] == 4


def test_workspace_lifecycle_summary_uses_generic_lifecycle_stage_distribution(tmp_path):
    db = WorkspaceLifecycleFakeDB(
        generic_summary={
            "total": 2,
            "modality_distribution": {"audio": 1, "text": 1},
            "status_distribution": {"processing": 1, "labeled": 1},
        },
    )

    response = _client(tmp_path, db).get("/api/integration/workspace-lifecycle/summary")

    assert response.status_code == 200
    payload = response.json()
    stages = {stage["key"]: stage for stage in payload["stages"]}
    assert payload["summary"]["lifecycle_stage_distribution"] == {
        "dataset_versions": 1,
        "processing": 1,
    }
    assert stages["collection"]["metrics"]["lifecycle_stage_distribution"] == {
        "dataset_versions": 1,
        "processing": 1,
    }
    assert stages["processing"]["status"] == "active"


def test_workspace_lifecycle_summary_prioritizes_missing_files_before_training(tmp_path):
    db = WorkspaceLifecycleFakeDB(
        images=[
            {
                "id": 1,
                "status": "labeled",
                "local_path": str(tmp_path / "missing-labeled.jpg"),
                "file_available": False,
            },
        ],
    )
    ready_export = tmp_path / "exports" / "ready.zip"
    ready_export.parent.mkdir(parents=True, exist_ok=True)
    ready_export.write_bytes(b"zip")
    db.set_system_status(
        "dataset_version_ds_ready",
        json.dumps(
            {
                "version_id": "ds_ready",
                "training_ready": True,
                "status": "ready",
                "summary": {"sample_count": 1, "export_format": "coco"},
                "artifacts": {
                    "export": {"format": "coco", "path": str(ready_export)}
                },
            }
        ),
    )

    response = _client(tmp_path, db).get("/api/integration/workspace-lifecycle/summary")

    assert response.status_code == 200
    payload = response.json()
    stages = {stage["key"]: stage for stage in payload["stages"]}
    assert payload["summary"]["missing_file_count"] == 1
    assert payload["summary"]["data_quality_status"] == "attention"
    assert payload["summary"]["ready_for_training"] is False
    assert stages["data_quality"]["status"] == "attention"
    assert stages["data_quality"]["metrics"]["missing_file_count"] == 1
    assert stages["training_prep"]["status"] == "blocked"
    assert payload["next_actions"][0]["key"] == "repair_missing_files"
    assert payload["next_actions"][0]["target_tab"] == "archive"
    progress = payload["workflow_progress"]
    progress_stages = {stage["key"]: stage for stage in progress["stages"]}
    assert progress["completion_percent"] == 14
    assert progress["current_stage_key"] == "data_quality"
    assert progress["current_stage_label"] == "Quality"
    assert progress["ready_for_training_handoff"] is False
    assert progress["next_action"]["key"] == "repair_missing_files"
    assert progress_stages["collection"]["complete"] is True
    assert progress_stages["data_quality"]["blocked"] is True
    assert progress_stages["dataset_versions"]["intrinsic_complete"] is True
    assert progress_stages["dataset_versions"]["complete"] is False
    assert progress_stages["dataset_versions"]["locked_by_prior_stage"] is True
    assert payload["next_actions"][0]["target_section"] == "storage_hygiene"
    assert payload["next_actions"][0]["cta_label"] == "检查存储问题"
