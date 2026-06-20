import datetime
import json
import math
import struct
import threading
import time
import wave
import zipfile
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api.routes import router as api_router
from src.db.db_manager import DBManager
from src.db.models import AssetProcessingJobModel, AssetProcessingWorkerModel
from src.exporter.manifest_exporter import ManifestDatasetExporter


class AssetCatalogTestConfig:
    def __init__(self, tmp_path: Path):
        self.values = {
            "server.auth.enabled": False,
            "database.db_type": "sqlite",
            "database.sqlite_path": str(tmp_path / "asset_catalog.db"),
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
                "legacy",
            ],
            "assets.default_source_type": "external",
            "assets.legacy_sync.enabled": True,
            "assets.legacy_sync.strict": True,
            "assets.legacy_sync.source_type": "legacy",
            "assets.legacy_sync.image_modality": "image",
            "assets.legacy_sync.video_modality": "video",
            "assets.legacy_sync.image_asset_id_prefix": "image:",
            "assets.legacy_sync.video_asset_id_prefix": "video:",
            "assets.legacy_sync.image_ref_kind": "image",
            "assets.legacy_sync.video_ref_kind": "video_task",
            "assets.legacy_sync.image_default_status": "ready",
            "assets.legacy_sync.video_default_status": "processing",
            "assets.legacy_sync.image_status_map": {
                "unlabeled": "ready",
                "labeled": "labeled",
                "processing": "processing",
                "discarded": "archived",
            },
            "assets.legacy_sync.video_status_map": {
                "processing": "processing",
                "completed": "ready",
                "failed": "failed",
            },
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
            "assets.derived_default_status": "ready",
            "assets.processing_source_type": "processor",
            "assets.annotation_complete_statuses": ["labeled", "exported"],
            "assets.status_transitions": {
                "collected": ["processing", "ready", "failed", "archived"],
                "processing": ["ready", "failed", "archived"],
                "ready": ["processing", "annotating", "labeled", "archived"],
                "annotating": ["labeled", "ready", "failed", "archived"],
                "labeled": ["processing", "exported", "archived"],
                "exported": ["processing", "archived"],
                "failed": ["processing", "archived"],
                "archived": [],
            },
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
            "assets.workspaces.default_status": "active",
            "assets.workspaces.allowed_statuses": ["active", "archived"],
            "assets.workspaces.default_membership_role": "member",
            "assets.workspaces.max_metadata_bytes": 4096,
            "assets.workspaces.default_list_limit": 25,
            "assets.workspaces.max_list_limit": 100,
            "assets.max_annotation_payload_bytes": 8192,
            "assets.annotation_templates": [
                {
                    "annotation_type": "transcript",
                    "label": "音频转写",
                    "modalities": ["audio", "video"],
                    "description": "保存音视频资产的人工或机器转写文本。",
                    "payload_template": {
                        "text": "",
                        "speaker": "",
                        "language": "zh",
                    },
                    "required_payload_fields": ["text"],
                },
                {
                    "annotation_type": "intent",
                    "label": "文本意图",
                    "modalities": ["text", "document"],
                    "description": "保存文本或文档资产的意图标签。",
                    "payload_template": {
                        "intent": "",
                        "confidence_note": "",
                    },
                    "required_payload_fields": ["intent"],
                },
                {
                    "annotation_type": "topic",
                    "label": "主题标签",
                    "modalities": ["text", "document", "table"],
                    "description": "保存资产主题或领域标签。",
                    "payload_template": {
                        "topic": "",
                    },
                    "required_payload_fields": ["topic"],
                },
            ],
            "assets.default_annotation_type_by_modality": {
                "audio": "transcript",
                "video": "transcript",
                "text": "intent",
                "document": "intent",
                "table": "topic",
            },
            "assets.max_processing_payload_bytes": 8192,
            "assets.lineage_max_depth": 20,
            "assets.processing_jobs.queued_status": "queued",
            "assets.processing_jobs.running_status": "running",
            "assets.processing_jobs.completed_status": "completed",
            "assets.processing_jobs.failed_status": "failed",
            "assets.processing_jobs.processing_asset_status": "processing",
            "assets.processing_jobs.default_priority": 0,
            "assets.processing_jobs.min_priority": -100,
            "assets.processing_jobs.max_priority": 100,
            "assets.processing_jobs.default_list_limit": 20,
            "assets.processing_jobs.max_list_limit": 100,
            "assets.processing_jobs.default_max_attempts": 3,
            "assets.processing_jobs.min_max_attempts": 1,
            "assets.processing_jobs.max_max_attempts": 10,
            "assets.processing_jobs.default_lease_seconds": 60,
            "assets.processing_jobs.min_lease_seconds": 10,
            "assets.processing_jobs.max_lease_seconds": 300,
            "assets.processing_jobs.recovery_batch_limit": 100,
            "assets.processing_jobs.batch_create_limit": 50,
            "assets.processing_job_events.default_list_limit": 50,
            "assets.processing_job_events.max_list_limit": 200,
            "assets.local_processing.default_concurrency": 1,
            "assets.local_processing.max_concurrency": 1,
            "assets.local_processing.concurrent_worker_id_template": "{worker_id}-slot-{slot}",
            "assets.processing_operator_registry.allow_unregistered": False,
            "assets.processing_operator_registry.operators": [
                {
                    "name": "denoise_audio",
                    "version": "2.1",
                    "label": "音频降噪",
                    "description": "降低宽带噪声。",
                    "category": "enhancement",
                    "input_modalities": ["audio"],
                    "output_modalities": ["audio"],
                    "enabled": True,
                    "parameter_schema": {
                        "type": "object",
                        "properties": {
                            "strength": {
                                "type": "number",
                                "minimum": 0,
                                "maximum": 1,
                                "default": 0.25,
                            }
                        },
                        "additionalProperties": False,
                    },
                },
                {
                    "name": "transcribe",
                    "version": "1.0",
                    "label": "语音转写",
                    "category": "extraction",
                    "input_modalities": ["audio"],
                    "output_modalities": ["text"],
                    "enabled": True,
                    "parameter_schema": {
                        "type": "object",
                        "properties": {},
                        "additionalProperties": False,
                    },
                },
                {
                    "name": "extract_text",
                    "version": "1.0",
                    "label": "文档文本提取",
                    "category": "extraction",
                    "input_modalities": ["document"],
                    "output_modalities": ["text"],
                    "enabled": True,
                    "parameter_schema": {
                        "type": "object",
                        "properties": {
                            "language": {
                                "type": "string",
                                "enum": ["zh", "en"],
                            }
                        },
                        "required": ["language"],
                        "additionalProperties": False,
                    },
                },
                {
                    "name": "decode_sensor_frame",
                    "version": "1.0",
                    "label": "传感器帧解码",
                    "category": "decode",
                    "input_modalities": ["binary"],
                    "output_modalities": ["table"],
                    "enabled": True,
                    "parameter_schema": {
                        "type": "object",
                        "properties": {},
                        "additionalProperties": False,
                    },
                },
                {
                    "name": "normalize_table",
                    "version": "1.0",
                    "label": "表格标准化",
                    "category": "normalization",
                    "input_modalities": ["table"],
                    "output_modalities": ["table"],
                    "enabled": True,
                    "parameter_schema": {
                        "type": "object",
                        "properties": {},
                        "additionalProperties": False,
                    },
                },
                {
                    "name": "disabled_audio_operator",
                    "version": "1.0",
                    "label": "停用算子",
                    "category": "testing",
                    "input_modalities": ["audio"],
                    "output_modalities": ["audio"],
                    "enabled": False,
                    "parameter_schema": {"type": "object"},
                },
            ],
            "assets.processing_workers.offline_after_seconds": 60,
            "assets.processing_workers.require_registered_workers": False,
            "assets.processing_workers.max_metadata_bytes": 4096,
            "assets.processing_workers.default_list_limit": 20,
            "assets.processing_workers.max_list_limit": 100,
            "assets.export_page_size": 100,
            "export.manifest.assets_subdir": "assets",
            "export.manifest.filename": "manifest.jsonl",
            "export.manifest.include_local_files": True,
            "export.manifest.metadata_filename": "dataset.json",
            "export.manifest.schema_version": "1.0",
            "export.archive_temp_suffix": ".partial",
            "export.package_verification.enabled": True,
            "export.package_verification.allowed_extensions": [".zip"],
            "export.package_verification.max_entries": 1000,
            "export.package_verification.max_total_uncompressed_bytes": 104857600,
            "export.package_verification.max_compression_ratio": 100.0,
            "export.package_verification.max_manifest_bytes": 1048576,
            "export.package_verification.hash_chunk_size_bytes": 4096,
            "storage.export_dir": str(tmp_path / "exports"),
            "storage.export_temp_dir": str(tmp_path / "export_tmp"),
            "storage.dataset_version_dir": str(tmp_path / "dataset_versions"),
            "dataset_versions.training_ready_min_samples": 1,
            "dataset_versions.status_key_prefix": "dataset_version_",
            "dataset_versions.handoff_manifest_suffix": ".handoff.json",
            "dataset_versions.handoff_manifest_schema_version": "1.0",
            "dataset_versions.handoff_manifest_purpose": "external_training_preparation_handoff",
            "dataset_versions.handoff_manifest_platform_role": "prepare_and_package_data_only",
            "dataset_versions.handoff_manifest_in_platform_training": False,
            "training_preparation.minimum_samples": 1,
            "training_preparation.generic.minimum_annotated_assets": 1,
            "annotation_quality.generic.enabled": True,
            "annotation_quality.generic.blocking_severities": ["error"],
            "annotation_quality.generic.issue_limit": 100,
            "annotation_quality.generic.require_non_empty_custom_payload": True,
            "annotation_quality.generic.minimum_confidence_by_source": {
                "ai": 0.8,
            },
            "annotation_quality.generic.batch_max_items": 100,
            "training_preparation.task_types": [
                "classification",
                "detection",
                "segmentation",
            ],
            "training_preparation.export_formats": ["manifest"],
            "training_preparation.snapshot.enabled": False,
            "crawler.asset_catalog.auto_register": True,
            "crawler.asset_catalog.source_type": "crawler",
            "crawler.asset_catalog.modality_by_media_type": {
                "image": "image",
                "video": "video",
            },
            "storage.upload.asset_catalog.auto_register": True,
            "storage.upload.asset_catalog.source_type": "upload",
            "storage.upload.asset_catalog.status": "ready",
            "storage.upload.allowed_extensions_by_modality": {
                "image": [".jpg", ".jpeg", ".png"],
                "video": [".mp4", ".webm"],
                "audio": [".wav", ".mp3"],
                "text": [".txt", ".jsonl"],
                "pointcloud": [".pcd", ".ply", ".bin"],
                "table": [".csv", ".tsv", ".parquet"],
                "document": [".pdf", ".docx", ".md"],
                "binary": [".bin", ".dat"],
            },
            "storage.upload.max_total_size_bytes": 2147483648,
            "crawler.provenance_manifest_subdir": "crawl_manifests",
            "storage.reports_dir": str(tmp_path / "reports"),
            "storage.integrity.batch_size": 20,
            "storage.integrity.snapshot_ttl_seconds": 3600,
            "storage.integrity.max_run_seconds": 300,
            "storage.integrity.issue_limit": 25,
            "storage.integrity.auto_refresh": True,
            "storage.integrity.prefer_celery": False,
            "storage.integrity.auto_refresh_on_empty": True,
            "storage.integrity.sources": ["generic", "image", "video"],
            "active_learning.drift_confidence_threshold": 0.5,
        }

    def get(self, key, default=None):
        return self.values.get(key, default)


@pytest.fixture
def asset_client(tmp_path):
    config = AssetCatalogTestConfig(tmp_path)
    db = DBManager(config)
    app = FastAPI()
    app.state.config = config
    app.state.db = db
    app.include_router(api_router, prefix="/api")

    with TestClient(app) as client:
        yield client, db

    db.Session.remove()
    db.engine.dispose()


def test_generic_asset_registration_and_annotation_versioning(asset_client):
    client, _db = asset_client

    create_response = client.post(
        "/api/assets",
        json={
            "name": "support-call.wav",
            "uri": "s3://datasets/support-call.wav",
            "modality": "audio",
            "mime_type": "audio/wav",
            "source_type": "external",
            "metadata": {"language": "zh-CN", "channel_count": 1},
        },
    )

    assert create_response.status_code == 201
    asset = create_response.json()
    assert asset["asset_id"].startswith("asset_")
    assert asset["modality"] == "audio"
    assert asset["status"] == "collected"
    assert asset["lifecycle_stage"] == "collection"
    assert asset["metadata"]["language"] == "zh-CN"
    assert asset["legacy_ref"] is None

    list_response = client.get("/api/assets?modality=audio&include_legacy=false")
    assert list_response.status_code == 200
    listing = list_response.json()
    assert listing["total"] == 1
    assert listing["items"][0]["asset_id"] == asset["asset_id"]
    assert listing["items"][0]["lifecycle_stage"] == "collection"

    first_annotation = client.post(
        f"/api/assets/{asset['asset_id']}/annotations",
        json={
            "annotation_type": "transcript",
            "label": "speech",
            "payload": {"text": "第一版转写"},
            "source": "human",
            "confidence": 1.0,
        },
    )
    assert first_annotation.status_code == 201
    assert first_annotation.json()["version"] == 1

    second_annotation = client.post(
        f"/api/assets/{asset['asset_id']}/annotations",
        json={
            "annotation_type": "transcript",
            "label": "speech",
            "payload": {"text": "第二版转写"},
            "source": "human",
            "confidence": 1.0,
        },
    )
    assert second_annotation.status_code == 201
    assert second_annotation.json()["version"] == 2

    latest_response = client.get(
        f"/api/assets/{asset['asset_id']}/annotations?annotation_type=transcript"
    )
    assert latest_response.status_code == 200
    latest = latest_response.json()
    assert len(latest) == 1
    assert latest[0]["version"] == 2
    assert latest[0]["payload"]["text"] == "第二版转写"

    history_response = client.get(
        f"/api/assets/{asset['asset_id']}/annotations"
        "?annotation_type=transcript&latest_only=false"
    )
    assert history_response.status_code == 200
    assert [item["version"] for item in history_response.json()] == [2, 1]
    refreshed_asset = client.get(f"/api/assets/{asset['asset_id']}").json()
    assert refreshed_asset["status"] == "labeled"
    assert refreshed_asset["lifecycle_stage"] == "dataset_versions"


def test_asset_workspace_scopes_generic_assets(asset_client):
    client, _db = asset_client

    workspace_response = client.post(
        "/api/assets/workspaces",
        json={
            "name": "客户语音训练集",
            "description": "隔离语音采集、标注和训练准备的工作空间",
            "metadata": {"owner": "speech-team"},
        },
    )
    assert workspace_response.status_code == 201
    workspace = workspace_response.json()
    assert workspace["workspace_id"].startswith("workspace_")
    assert workspace["name"] == "客户语音训练集"
    assert workspace["status"] == "active"
    assert workspace["metadata"] == {"owner": "speech-team"}

    workspace_list = client.get("/api/assets/workspaces")
    assert workspace_list.status_code == 200
    assert workspace_list.json()["items"][0]["workspace_id"] == workspace["workspace_id"]

    scoped_asset = client.post(
        "/api/assets",
        json={
            "name": "workspace-call.wav",
            "uri": "s3://datasets/workspaces/call.wav",
            "modality": "audio",
            "source_type": "external",
            "workspace_id": workspace["workspace_id"],
            "metadata": {},
        },
    )
    assert scoped_asset.status_code == 201
    asset = scoped_asset.json()
    assert asset["workspace_ids"] == [workspace["workspace_id"]]

    unscoped_asset = client.post(
        "/api/assets",
        json={
            "name": "global-note.txt",
            "uri": "s3://datasets/workspaces/global-note.txt",
            "modality": "text",
            "source_type": "external",
            "metadata": {},
        },
    )
    assert unscoped_asset.status_code == 201

    scoped_list = client.get(
        f"/api/assets?include_legacy=false&workspace_id={workspace['workspace_id']}"
    )
    assert scoped_list.status_code == 200
    scoped_payload = scoped_list.json()
    assert scoped_payload["total"] == 1
    assert scoped_payload["items"][0]["asset_id"] == asset["asset_id"]
    assert scoped_payload["workspace_id"] == workspace["workspace_id"]

    scoped_summary = client.get(
        f"/api/assets/summary?include_legacy=false&workspace_id={workspace['workspace_id']}"
    )
    assert scoped_summary.status_code == 200
    summary = scoped_summary.json()
    assert summary["total"] == 1
    assert summary["generic_count"] == 1
    assert summary["modality_distribution"] == {"audio": 1}
    assert summary["workspace_id"] == workspace["workspace_id"]

    global_summary = client.get("/api/assets/summary?include_legacy=false")
    assert global_summary.status_code == 200
    assert global_summary.json()["total"] == 2

    missing_workspace = client.post(
        "/api/assets",
        json={
            "name": "missing-workspace.wav",
            "uri": "s3://datasets/workspaces/missing.wav",
            "modality": "audio",
            "source_type": "external",
            "workspace_id": "workspace_missing",
            "metadata": {},
        },
    )
    assert missing_workspace.status_code == 404


def test_existing_asset_uri_can_join_multiple_workspaces(asset_client):
    client, _db = asset_client

    first_workspace = client.post(
        "/api/assets/workspaces",
        json={"name": "第一批数据", "description": "", "metadata": {}},
    ).json()
    second_workspace = client.post(
        "/api/assets/workspaces",
        json={"name": "复用训练集", "description": "", "metadata": {}},
    ).json()

    first_asset = client.post(
        "/api/assets",
        json={
            "name": "shared.wav",
            "uri": "s3://datasets/shared.wav",
            "modality": "audio",
            "source_type": "external",
            "workspace_id": first_workspace["workspace_id"],
            "metadata": {},
        },
    ).json()
    second_asset = client.post(
        "/api/assets",
        json={
            "name": "shared duplicate.wav",
            "uri": "s3://datasets/shared.wav",
            "modality": "audio",
            "source_type": "external",
            "workspace_id": second_workspace["workspace_id"],
            "metadata": {},
        },
    ).json()

    assert second_asset["asset_id"] == first_asset["asset_id"]
    assert set(second_asset["workspace_ids"]) == {
        first_workspace["workspace_id"],
        second_workspace["workspace_id"],
    }

    second_list = client.get(
        "/api/assets"
        f"?include_legacy=false&workspace_id={second_workspace['workspace_id']}"
    )
    assert second_list.status_code == 200
    assert second_list.json()["items"][0]["asset_id"] == first_asset["asset_id"]


def test_asset_processing_jobs_can_be_scoped_by_workspace(asset_client):
    client, _db = asset_client

    audio_workspace = client.post(
        "/api/assets/workspaces",
        json={"name": "Audio processing batch", "description": "", "metadata": {}},
    ).json()
    document_workspace = client.post(
        "/api/assets/workspaces",
        json={"name": "Document extraction batch", "description": "", "metadata": {}},
    ).json()

    audio_asset = client.post(
        "/api/assets",
        json={
            "name": "workspace-audio.wav",
            "uri": "s3://datasets/workspace-scope/audio.wav",
            "modality": "audio",
            "source_type": "external",
            "workspace_id": audio_workspace["workspace_id"],
            "metadata": {},
        },
    ).json()
    document_asset = client.post(
        "/api/assets",
        json={
            "name": "workspace-document.pdf",
            "uri": "s3://datasets/workspace-scope/document.pdf",
            "modality": "document",
            "source_type": "external",
            "workspace_id": document_workspace["workspace_id"],
            "metadata": {},
        },
    ).json()

    audio_job_response = client.post(
        f"/api/assets/{audio_asset['asset_id']}/processing-jobs",
        json={
            "operation": {
                "name": "denoise_audio",
                "parameters": {"strength": 0.25},
            }
        },
    )
    assert audio_job_response.status_code == 201, audio_job_response.text
    audio_job = audio_job_response.json()

    document_job_response = client.post(
        f"/api/assets/{document_asset['asset_id']}/processing-jobs",
        json={
            "operation": {
                "name": "extract_text",
                "parameters": {"language": "zh"},
            }
        },
    )
    assert document_job_response.status_code == 201, document_job_response.text
    document_job = document_job_response.json()

    audio_jobs = client.get(
        "/api/assets/processing-jobs"
        f"?workspace_id={audio_workspace['workspace_id']}"
    )
    assert audio_jobs.status_code == 200, audio_jobs.text
    audio_payload = audio_jobs.json()
    assert audio_payload["workspace_id"] == audio_workspace["workspace_id"]
    assert audio_payload["count"] == 1
    assert [item["job_id"] for item in audio_payload["items"]] == [
        audio_job["job_id"]
    ]

    document_jobs = client.get(
        "/api/assets/processing-jobs"
        f"?status=queued&workspace_id={document_workspace['workspace_id']}"
    )
    assert document_jobs.status_code == 200, document_jobs.text
    assert document_jobs.json()["workspace_id"] == document_workspace["workspace_id"]
    assert [item["job_id"] for item in document_jobs.json()["items"]] == [
        document_job["job_id"]
    ]

    audio_summary = client.get(
        "/api/assets/processing-jobs/summary"
        f"?workspace_id={audio_workspace['workspace_id']}"
    )
    assert audio_summary.status_code == 200, audio_summary.text
    summary = audio_summary.json()
    assert summary["workspace_id"] == audio_workspace["workspace_id"]
    assert summary["total_count"] == 1
    assert summary["queued_count"] == 1
    assert summary["status_counts"] == {
        "queued": 1,
        "running": 0,
        "completed": 0,
        "failed": 0,
    }
    assert summary["queued_operator_counts"] == [
        {
            "operator_name": "denoise_audio",
            "modality": "audio",
            "queued_count": 1,
        }
    ]

    global_summary = client.get("/api/assets/processing-jobs/summary")
    assert global_summary.status_code == 200, global_summary.text
    assert global_summary.json()["total_count"] == 2

    missing_jobs = client.get(
        "/api/assets/processing-jobs?workspace_id=workspace_missing"
    )
    assert missing_jobs.status_code == 404

    missing_summary = client.get(
        "/api/assets/processing-jobs/summary?workspace_id=workspace_missing"
    )
    assert missing_summary.status_code == 404


def test_asset_catalog_normalizes_legacy_images_and_video_tasks(asset_client, tmp_path):
    client, db = asset_client
    image_path = tmp_path / "legacy-image.jpg"
    video_path = tmp_path / "legacy-video.mp4"
    image_path.write_bytes(b"image")
    video_path.write_bytes(b"video")

    image_id = db.add_image(image_path.name, str(image_path))
    db.add_video_task("video-task-1", str(video_path))

    response = client.get("/api/assets?include_legacy=true")

    assert response.status_code == 200
    payload = response.json()
    items = {item["asset_id"]: item for item in payload["items"]}
    assert items[f"image:{image_id}"]["modality"] == "image"
    assert items[f"image:{image_id}"]["legacy_ref"] == {
        "kind": "image",
        "id": str(image_id),
    }
    assert items["video:video-task-1"]["modality"] == "video"
    assert items["video:video-task-1"]["legacy_ref"] == {
        "kind": "video_task",
        "id": "video-task-1",
    }


def test_legacy_image_and_video_writes_register_canonical_assets(
    asset_client,
    tmp_path,
):
    client, db = asset_client
    image_path = tmp_path / "canonical-image.jpg"
    video_path = tmp_path / "canonical-video.mp4"
    image_path.write_bytes(b"image")
    video_path.write_bytes(b"video")

    image_id = db.add_image(image_path.name, str(image_path))
    db.add_video_task("canonical-video-task", str(video_path))

    image_asset = db.get_asset(f"image:{image_id}")
    video_asset = db.get_asset("video:canonical-video-task")
    assert image_asset["modality"] == "image"
    assert image_asset["source_type"] == "legacy"
    assert image_asset["legacy_ref"] == {"kind": "image", "id": str(image_id)}
    assert image_asset["uri"] == str(image_path.resolve())
    assert video_asset["modality"] == "video"
    assert video_asset["source_type"] == "legacy"
    assert video_asset["legacy_ref"] == {
        "kind": "video_task",
        "id": "canonical-video-task",
    }

    response = client.get("/api/assets?include_legacy=true")

    assert response.status_code == 200
    payload = response.json()
    asset_ids = [item["asset_id"] for item in payload["items"]]
    assert asset_ids.count(f"image:{image_id}") == 1
    assert asset_ids.count("video:canonical-video-task") == 1
    assert payload["total"] == 2


def test_synced_legacy_image_can_enter_generic_asset_workflow(
    asset_client,
    tmp_path,
):
    client, db = asset_client
    image_path = tmp_path / "workflow-image.jpg"
    image_path.write_bytes(b"image")
    image_id = db.add_image(image_path.name, str(image_path))

    response = client.patch(
        f"/api/assets/image:{image_id}/status",
        json={"status": "annotating"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["asset_id"] == f"image:{image_id}"
    assert payload["status"] == "annotating"


def test_asset_catalog_summary_combines_generic_and_legacy_modalities(asset_client, tmp_path):
    client, db = asset_client
    image_path = tmp_path / "summary-image.jpg"
    video_path = tmp_path / "summary-video.mp4"
    image_path.write_bytes(b"image")
    video_path.write_bytes(b"video")
    db.add_image(image_path.name, str(image_path))
    db.add_video_task("summary-video", str(video_path))

    create_response = client.post(
        "/api/assets",
        json={
            "name": "summary-audio.wav",
            "uri": "s3://datasets/summary-audio.wav",
            "modality": "audio",
            "source_type": "external",
            "metadata": {},
        },
    )
    assert create_response.status_code == 201

    response = client.get("/api/assets/summary")

    assert response.status_code == 200
    summary = response.json()
    assert summary["total"] == 3
    assert summary["generic_count"] == 3
    assert summary["legacy_count"] == 0
    assert summary["modality_distribution"] == {
        "audio": 1,
        "image": 1,
        "video": 1,
    }
    assert summary["lifecycle_stage_distribution"]["collection"] == 1
    assert summary["lifecycle_stage_distribution"]["annotation"] == 1
    assert summary["lifecycle_stage_distribution"]["processing"] == 1


def test_asset_catalog_summary_groups_assets_by_lifecycle_stage(asset_client):
    client, _db = asset_client
    collected = client.post(
        "/api/assets",
        json={
            "name": "raw-note.txt",
            "uri": "s3://datasets/raw-note.txt",
            "modality": "text",
            "source_type": "external",
            "metadata": {},
        },
    ).json()
    client.post(
        "/api/assets",
        json={
            "name": "processing-audio.wav",
            "uri": "s3://datasets/processing-audio.wav",
            "modality": "audio",
            "status": "processing",
            "source_type": "external",
            "metadata": {},
        },
    )
    client.post(
        f"/api/assets/{collected['asset_id']}/annotations",
        json={
            "annotation_type": "topic",
            "label": "support",
            "payload": {"topic": "support"},
        },
    )

    response = client.get("/api/assets/summary?include_legacy=false")

    assert response.status_code == 200
    assert response.json()["lifecycle_stage_distribution"] == {
        "dataset_versions": 1,
        "processing": 1,
    }


def test_asset_catalog_surfaces_storage_quality_for_missing_local_assets(asset_client, tmp_path):
    client, db = asset_client
    missing_legacy_path = tmp_path / "missing-legacy.jpg"
    missing_generic_path = tmp_path / "missing-generic.txt"
    image_id = db.add_image(missing_legacy_path.name, str(missing_legacy_path))

    create_response = client.post(
        "/api/assets",
        json={
            "name": missing_generic_path.name,
            "uri": str(missing_generic_path),
            "modality": "text",
            "source_type": "external",
            "metadata": {},
        },
    )
    assert create_response.status_code == 201
    generic_asset = create_response.json()
    assert generic_asset["storage_state"] == "missing"
    assert "missing_file" in generic_asset["quality_flags"]

    list_response = client.get("/api/assets?include_legacy=true")
    assert list_response.status_code == 200
    items = {item["asset_id"]: item for item in list_response.json()["items"]}
    assert items[f"image:{image_id}"]["storage_state"] == "missing"
    assert "missing_file" in items[f"image:{image_id}"]["quality_flags"]
    assert items[generic_asset["asset_id"]]["storage_state"] == "missing"

    scan_response = client.post("/api/assets/storage-integrity/scans")
    assert scan_response.status_code == 202

    summary_response = client.get("/api/assets/summary?include_legacy=true")
    assert summary_response.status_code == 200
    summary = summary_response.json()
    assert summary["missing_file_count"] == 2
    assert summary["file_backed_asset_count"] == 2
    assert summary["storage_state_distribution"]["missing"] == 2
    assert summary["data_quality_status"] == "attention"


def test_asset_catalog_rejects_modalities_not_enabled_in_config(asset_client):
    client, _db = asset_client

    response = client.post(
        "/api/assets",
        json={
            "name": "sample.xyz",
            "uri": "file:///datasets/sample.xyz",
            "modality": "hologram",
            "source_type": "external",
            "metadata": {},
        },
    )

    assert response.status_code == 400
    assert "modality" in response.json()["detail"].lower()


def test_asset_catalog_capabilities_are_config_driven(asset_client):
    client, db = asset_client
    db.config.values["assets.local_processing.max_batch_run_seconds"] = 42.5

    response = client.get("/api/assets/capabilities")

    assert response.status_code == 200
    payload = response.json()
    assert "audio" in payload["supported_modalities"]
    assert "sensor" in payload["supported_source_types"]
    assert payload["processing_jobs"]["batch_create_limit"] == 50
    assert "dataset_versions" in payload["supported_lifecycle_stages"]
    assert payload["lifecycle_stage_by_status"]["labeled"] == "dataset_versions"
    assert payload["default_source_type"] == "external"
    assert payload["default_status"] == "collected"
    assert payload["upload"]["auto_register"] is True
    assert payload["upload"]["source_type"] == "upload"
    assert payload["upload"]["status"] == "ready"
    assert payload["local_processing"]["max_batch_run_seconds"] == 42.5
    assert payload["local_processing"]["default_concurrency"] == 1
    assert payload["local_processing"]["max_concurrency"] == 1
    assert ".wav" in payload["upload"]["allowed_extensions_by_modality"]["audio"]
    assert ".pcd" in payload["upload"]["allowed_extensions_by_modality"]["pointcloud"]
    assert payload["default_annotation_type_by_modality"]["audio"] == "transcript"
    transcript_template = next(
        template
        for template in payload["annotation_templates"]
        if template["annotation_type"] == "transcript"
    )
    assert transcript_template["modalities"] == ["audio", "video"]
    assert transcript_template["payload_template"]["text"] == ""
    assert transcript_template["required_payload_fields"] == ["text"]


def test_asset_annotation_validates_configured_template_payload(asset_client):
    client, _db = asset_client
    asset = client.post(
        "/api/assets",
        json={
            "name": "call.wav",
            "uri": "file:///datasets/call.wav",
            "modality": "audio",
            "source_type": "external",
            "metadata": {},
        },
    ).json()

    missing_required = client.post(
        f"/api/assets/{asset['asset_id']}/annotations",
        json={
            "annotation_type": "transcript",
            "label": "speech",
            "payload": {"speaker": "agent"},
        },
    )

    assert missing_required.status_code == 400
    assert "text" in missing_required.json()["detail"]

    saved = client.post(
        f"/api/assets/{asset['asset_id']}/annotations",
        json={
            "annotation_type": "transcript",
            "label": "speech",
            "payload": {"text": "您好", "speaker": "agent"},
        },
    )

    assert saved.status_code == 201
    assert saved.json()["payload"]["text"] == "您好"


def test_asset_catalog_rejects_source_types_not_enabled_in_config(asset_client):
    client, _db = asset_client

    response = client.post(
        "/api/assets",
        json={
            "name": "unknown-source.txt",
            "uri": "s3://datasets/unknown-source.txt",
            "modality": "text",
            "source_type": "telepathy",
            "metadata": {},
        },
    )

    assert response.status_code == 400
    assert "source_type" in response.json()["detail"].lower()


def test_crawl_results_are_registered_as_generic_assets(asset_client, monkeypatch, tmp_path):
    from src.api.routes import crawler as crawler_route

    client, _db = asset_client
    workspace = client.post(
        "/api/assets/workspaces",
        json={"name": "Crawl workspace", "description": "", "metadata": {}},
    ).json()
    image_path = tmp_path / "crawl-image.jpg"
    image_path.write_bytes(b"image")

    monkeypatch.setattr(crawler_route, "GeneralImageCrawler", lambda _config: object())
    monkeypatch.setattr(
        crawler_route,
        "_run_crawler_with_diagnostics",
        lambda _crawler, _url: {
            "saved_paths": [str(image_path)],
            "assets": [
                {
                    "local_path": str(image_path),
                    "source_url": "https://cdn.example.test/crawl-image.jpg",
                }
            ],
            "diagnostics": {"status": "success", "stage": "download"},
        },
    )

    response = client.post(
        "/api/crawl",
        json={
            "url": "https://example.test/gallery",
            "workspace_id": workspace["workspace_id"],
            "source_governance": {
                "authorization_status": "permission_granted",
                "intended_use": "training_dataset",
            },
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["asset_catalog"]["registered_count"] == 1
    generic_asset_id = payload["assets"][0]["generic_asset_id"]
    assert generic_asset_id in payload["asset_catalog"]["asset_ids"]

    catalog_asset = client.get(f"/api/assets/{generic_asset_id}").json()
    assert catalog_asset["modality"] == "image"
    assert catalog_asset["source_type"] == "crawler"
    assert catalog_asset["source_ref"] == "https://example.test/gallery"
    assert catalog_asset["workspace_ids"] == [workspace["workspace_id"]]
    assert catalog_asset["metadata"]["crawler"]["media_type"] == "image"
    assert catalog_asset["metadata"]["crawler"]["source_url"] == (
        "https://cdn.example.test/crawl-image.jpg"
    )
    assert payload["manifest_path"]


def test_asset_annotation_uses_configured_status_transition(asset_client):
    client, db = asset_client
    client.app.state.config.values["assets.annotated_status"] = "annotating"

    asset = client.post(
        "/api/assets",
        json={
            "name": "notes.txt",
            "uri": "s3://datasets/notes.txt",
            "modality": "text",
            "source_type": "external",
            "metadata": {},
        },
    ).json()

    response = client.post(
        f"/api/assets/{asset['asset_id']}/annotations",
        json={
            "annotation_type": "topic",
            "label": "support",
            "payload": {"topic": "support"},
        },
    )

    assert response.status_code == 201
    assert db.get_asset(asset["asset_id"])["status"] == "annotating"


def test_asset_registration_rejects_unknown_parent_asset(asset_client):
    client, _db = asset_client

    response = client.post(
        "/api/assets",
        json={
            "name": "derived.jsonl",
            "uri": "s3://datasets/derived.jsonl",
            "modality": "text",
            "source_type": "processor",
            "parent_asset_id": "asset_missing_parent",
            "metadata": {},
        },
    )

    assert response.status_code == 404
    assert "parent" in response.json()["detail"].lower()


def test_manifest_export_readiness_accepts_annotated_remote_generic_assets(asset_client):
    client, _db = asset_client
    asset = client.post(
        "/api/assets",
        json={
            "name": "support-call.wav",
            "uri": "s3://datasets/support-call.wav",
            "modality": "audio",
            "source_type": "external",
            "metadata": {"language": "zh-CN"},
        },
    ).json()
    client.post(
        f"/api/assets/{asset['asset_id']}/annotations",
        json={
            "annotation_type": "transcript",
            "label": "speech",
            "payload": {"text": "通用资产训练样本"},
        },
    )

    response = client.get("/api/export-dataset/readiness?format=manifest")

    assert response.status_code == 200
    payload = response.json()
    assert payload["ready"] is True
    assert payload["usable_assets"] == 1
    assert payload["annotation_count"] == 1
    assert payload["modality_distribution"] == {"audio": 1}
    assert payload["missing_file_assets"] == 0


def test_manifest_dataset_version_packages_generic_assets_and_annotations(
    asset_client,
    tmp_path,
):
    client, _db = asset_client
    audio_path = tmp_path / "meeting.wav"
    audio_path.write_bytes(b"audio bytes")
    asset = client.post(
        "/api/assets",
        json={
            "name": audio_path.name,
            "uri": str(audio_path),
            "modality": "audio",
            "mime_type": "audio/wav",
            "source_type": "upload",
            "metadata": {"language": "zh-CN"},
        },
    ).json()
    annotation_response = client.post(
        f"/api/assets/{asset['asset_id']}/annotations",
        json={
            "annotation_type": "transcript",
            "label": "meeting",
            "payload": {"text": "项目例会转写"},
            "source": "human",
        },
    )
    assert annotation_response.status_code == 201

    response = client.post(
        "/api/integration/dataset-versions/from-current-dataset",
        json={
            "name": "generic-audio-manifest-v1",
            "description": "Modality-neutral training snapshot.",
            "export_format": "manifest",
        },
    )

    assert response.status_code == 200, response.text
    version = response.json()
    assert version["training_ready"] is True
    assert version["summary"]["sample_count"] == 1
    assert version["summary"]["modality_distribution"] == {"audio": 1}
    assert version["samples"][0]["asset_id"] == asset["asset_id"]
    assert version["samples"][0]["modality"] == "audio"
    assert version["samples"][0]["annotations"][0]["payload"]["text"] == "项目例会转写"

    training_summary_response = client.get(
        f"/api/integration/dataset-versions/{version['version_id']}/training-summary"
    )
    assert training_summary_response.status_code == 200
    assert training_summary_response.json()["modality_distribution"] == {"audio": 1}

    export_path = Path(version["artifacts"]["export"]["path"])
    assert export_path.exists()
    with zipfile.ZipFile(export_path) as archive:
        names = set(archive.namelist())
        assert "dataset.json" in names
        assert "manifest.jsonl" in names
        manifest_rows = [
            json.loads(line)
            for line in archive.read("manifest.jsonl").decode("utf-8").splitlines()
            if line.strip()
        ]
        assert manifest_rows[0]["asset_id"] == asset["asset_id"]
        assert manifest_rows[0]["annotations"][0]["payload"]["text"] == "项目例会转写"
        archived_file = manifest_rows[0]["archive_path"]
        assert archived_file in names
        assert archive.read(archived_file) == b"audio bytes"


def test_manifest_dataset_version_freezes_multimodal_handoff_package(
    asset_client,
    tmp_path,
):
    client, _db = asset_client
    sample_specs = [
        {
            "filename": "camera-frame.png",
            "content": b"png bytes",
            "modality": "image",
            "mime_type": "image/png",
            "annotation_type": "classification",
            "label": "vehicle",
            "payload": {"class": "vehicle"},
        },
        {
            "filename": "traffic-clip.mp4",
            "content": b"video bytes",
            "modality": "video",
            "mime_type": "video/mp4",
            "annotation_type": "transcript",
            "label": "traffic",
            "payload": {"text": "traffic clip"},
        },
        {
            "filename": "support-call.wav",
            "content": b"audio bytes",
            "modality": "audio",
            "mime_type": "audio/wav",
            "annotation_type": "transcript",
            "label": "support",
            "payload": {"text": "support call"},
        },
        {
            "filename": "conversation.txt",
            "content": b"hello text",
            "modality": "text",
            "mime_type": "text/plain",
            "annotation_type": "intent",
            "label": "support",
            "payload": {"intent": "support"},
        },
        {
            "filename": "guide.md",
            "content": b"# Guide\nprepare data\n",
            "modality": "document",
            "mime_type": "text/markdown",
            "annotation_type": "intent",
            "label": "instruction",
            "payload": {"intent": "instruction"},
        },
        {
            "filename": "measurements.csv",
            "content": b"id,value\n1,42\n",
            "modality": "table",
            "mime_type": "text/csv",
            "annotation_type": "topic",
            "label": "metrics",
            "payload": {"topic": "metrics"},
        },
        {
            "filename": "scan.bin",
            "content": struct.pack("<ffff", 0.0, 1.0, 2.0, 0.5),
            "modality": "pointcloud",
            "mime_type": "application/octet-stream",
            "annotation_type": "bbox_3d",
            "label": "obstacle",
            "payload": {"center": [0.0, 1.0, 2.0], "size": [1.0, 1.0, 1.0]},
        },
    ]

    assets = []
    for spec in sample_specs:
        sample_path = tmp_path / spec["filename"]
        sample_path.write_bytes(spec["content"])
        asset_response = client.post(
            "/api/assets",
            json={
                "name": spec["filename"],
                "uri": str(sample_path),
                "modality": spec["modality"],
                "mime_type": spec["mime_type"],
                "source_type": "upload",
                "metadata": {"acceptance": True},
            },
        )
        assert asset_response.status_code == 201, asset_response.text
        asset = asset_response.json()
        assets.append(asset)
        annotation_response = client.post(
            f"/api/assets/{asset['asset_id']}/annotations",
            json={
                "annotation_type": spec["annotation_type"],
                "label": spec["label"],
                "payload": spec["payload"],
                "source": "human",
            },
        )
        assert annotation_response.status_code == 201, annotation_response.text

    response = client.post(
        "/api/integration/dataset-versions/from-current-dataset",
        json={
            "name": "mixed-modality-handoff-v1",
            "description": "Acceptance package for training-preparation handoff.",
            "export_format": "manifest",
        },
    )

    assert response.status_code == 200, response.text
    version = response.json()
    expected_distribution = {
        spec["modality"]: 1
        for spec in sample_specs
    }
    assert version["training_ready"] is True
    assert version["summary"]["sample_count"] == len(sample_specs)
    assert version["summary"]["modality_distribution"] == expected_distribution
    assert version["summary"]["annotation_quality"]["valid_assets"] == len(sample_specs)

    handoff_artifact = version["artifacts"]["handoff"]
    assert handoff_artifact["purpose"] == "external_training_preparation_handoff"
    assert handoff_artifact["handoff_ready"] is True
    assert handoff_artifact["in_platform_training"] is False

    handoff_payload = json.loads(Path(handoff_artifact["path"]).read_text(encoding="utf-8"))
    assert handoff_payload["purpose"] == "external_training_preparation_handoff"
    assert handoff_payload["handoff_ready"] is True
    assert handoff_payload["handoff"]["platform_role"] == "prepare_and_package_data_only"
    assert handoff_payload["handoff"]["in_platform_training"] is False
    assert handoff_payload["summary"]["modality_distribution"] == expected_distribution
    assert {sample["modality"] for sample in handoff_payload["samples"]} == set(
        expected_distribution
    )
    assert all(sample["annotation_count"] == 1 for sample in handoff_payload["samples"])

    export_path = Path(version["artifacts"]["export"]["path"])
    with zipfile.ZipFile(export_path) as archive:
        names = set(archive.namelist())
        metadata = json.loads(archive.read("dataset.json").decode("utf-8"))
        manifest_rows = [
            json.loads(line)
            for line in archive.read("manifest.jsonl").decode("utf-8").splitlines()
            if line.strip()
        ]

        assert metadata["sample_count"] == len(sample_specs)
        assert metadata["modality_distribution"] == expected_distribution
        assert metadata["lineage_sample_count"] == 0
        assert len(manifest_rows) == len(sample_specs)
        rows_by_modality = {row["modality"]: row for row in manifest_rows}
        assert set(rows_by_modality) == set(expected_distribution)
        for spec in sample_specs:
            row = rows_by_modality[spec["modality"]]
            assert row["asset_id"] in {asset["asset_id"] for asset in assets}
            assert row["archive_path"] in names
            assert row["archive_path"].startswith(f"assets/{spec['modality']}/")
            assert archive.read(row["archive_path"]) == spec["content"]
            assert row["annotations"][0]["annotation_type"] == spec["annotation_type"]
            assert row["annotations"][0]["payload"] == spec["payload"]


def test_manifest_export_failure_removes_partial_and_final_archives(
    asset_client,
    tmp_path,
    monkeypatch,
):
    client, db = asset_client
    sample_path = tmp_path / "atomic-export.txt"
    sample_path.write_text("atomic export", encoding="utf-8")
    asset_response = client.post(
        "/api/assets",
        json={
            "name": sample_path.name,
            "uri": str(sample_path),
            "modality": "text",
            "mime_type": "text/plain",
            "source_type": "upload",
            "metadata": {},
        },
    )
    assert asset_response.status_code == 201, asset_response.text
    asset = asset_response.json()
    annotation_response = client.post(
        f"/api/assets/{asset['asset_id']}/annotations",
        json={
            "annotation_type": "intent",
            "label": "acceptance",
            "payload": {"intent": "acceptance"},
        },
    )
    assert annotation_response.status_code == 201, annotation_response.text

    def fail_archive_write(*_args, **_kwargs):
        raise OSError("simulated archive write failure")

    monkeypatch.setattr(zipfile.ZipFile, "write", fail_archive_write)

    with pytest.raises(OSError, match="simulated archive write failure"):
        ManifestDatasetExporter(db.config, db).export()

    export_dir = Path(db.config.get("storage.export_dir"))
    temp_dir = Path(db.config.get("storage.export_temp_dir"))
    assert list(export_dir.glob("manifest_dataset_*.zip")) == []
    assert list(export_dir.glob(f"*{db.config.get('export.archive_temp_suffix')}")) == []
    assert list(temp_dir.iterdir()) == []


def test_manifest_dataset_version_excludes_quality_blocked_assets_and_records_report(
    asset_client,
):
    client, _db = asset_client
    valid_asset = client.post(
        "/api/assets",
        json={
            "name": "verified.wav",
            "uri": "s3://datasets/verified.wav",
            "modality": "audio",
            "source_type": "external",
            "metadata": {},
        },
    ).json()
    blocked_asset = client.post(
        "/api/assets",
        json={
            "name": "unverified.wav",
            "uri": "s3://datasets/unverified.wav",
            "modality": "audio",
            "source_type": "external",
            "metadata": {},
        },
    ).json()
    client.post(
        f"/api/assets/{valid_asset['asset_id']}/annotations",
        json={
            "annotation_type": "transcript",
            "label": "speech",
            "payload": {"text": "verified human transcript"},
            "source": "human",
        },
    )
    client.post(
        f"/api/assets/{blocked_asset['asset_id']}/annotations",
        json={
            "annotation_type": "transcript",
            "label": "speech",
            "payload": {"text": "unverified machine transcript"},
            "source": "ai",
            "confidence": 0.2,
        },
    )

    response = client.post(
        "/api/integration/dataset-versions/from-current-dataset",
        json={
            "name": "quality-gated-manifest-v1",
            "description": "Only quality-approved samples may be handed off.",
            "export_format": "manifest",
        },
    )

    assert response.status_code == 200, response.text
    version = response.json()
    assert version["summary"]["sample_count"] == 1
    assert [sample["asset_id"] for sample in version["samples"]] == [
        valid_asset["asset_id"]
    ]
    quality = version["summary"]["annotation_quality"]
    assert quality["valid_assets"] == 1
    assert quality["invalid_assets"] == 1
    assert quality["invalid_annotation_count"] == 1
    assert quality["issues"][0]["asset_id"] == blocked_asset["asset_id"]

    export_path = Path(version["artifacts"]["export"]["path"])
    with zipfile.ZipFile(export_path) as archive:
        rows = [
            json.loads(line)
            for line in archive.read("manifest.jsonl").decode("utf-8").splitlines()
            if line.strip()
        ]
    assert [row["asset_id"] for row in rows] == [valid_asset["asset_id"]]


def test_manifest_dataset_version_can_be_scoped_by_workspace(
    asset_client,
):
    client, _db = asset_client
    audio_workspace = client.post(
        "/api/assets/workspaces",
        json={"name": "Audio training workspace", "description": "", "metadata": {}},
    ).json()
    text_workspace = client.post(
        "/api/assets/workspaces",
        json={"name": "Text training workspace", "description": "", "metadata": {}},
    ).json()

    audio_asset = client.post(
        "/api/assets",
        json={
            "name": "workspace-version-audio.wav",
            "uri": "s3://datasets/workspace-version/audio.wav",
            "modality": "audio",
            "source_type": "external",
            "workspace_id": audio_workspace["workspace_id"],
            "metadata": {},
        },
    ).json()
    text_asset = client.post(
        "/api/assets",
        json={
            "name": "workspace-version-text.txt",
            "uri": "s3://datasets/workspace-version/text.txt",
            "modality": "text",
            "source_type": "external",
            "workspace_id": text_workspace["workspace_id"],
            "metadata": {},
        },
    ).json()

    audio_annotation = client.post(
        f"/api/assets/{audio_asset['asset_id']}/annotations",
        json={
            "annotation_type": "transcript",
            "label": "speech",
            "payload": {"text": "workspace scoped audio"},
        },
    )
    assert audio_annotation.status_code == 201
    text_annotation = client.post(
        f"/api/assets/{text_asset['asset_id']}/annotations",
        json={
            "annotation_type": "intent",
            "label": "support",
            "payload": {"intent": "support"},
        },
    )
    assert text_annotation.status_code == 201

    response = client.post(
        "/api/integration/dataset-versions/from-current-dataset",
        json={
            "name": "audio-workspace-manifest-v1",
            "description": "Only the selected workspace should be frozen.",
            "export_format": "manifest",
            "workspace_id": audio_workspace["workspace_id"],
        },
    )

    assert response.status_code == 200, response.text
    version = response.json()
    assert version["workspace_id"] == audio_workspace["workspace_id"]
    assert version["summary"]["workspace_id"] == audio_workspace["workspace_id"]
    assert version["summary"]["sample_count"] == 1
    assert version["summary"]["modality_distribution"] == {"audio": 1}
    assert [sample["asset_id"] for sample in version["samples"]] == [
        audio_asset["asset_id"]
    ]

    with zipfile.ZipFile(version["artifacts"]["export"]["path"]) as archive:
        manifest_rows = [
            json.loads(line)
            for line in archive.read("manifest.jsonl").decode("utf-8").splitlines()
            if line.strip()
        ]
    assert [row["asset_id"] for row in manifest_rows] == [audio_asset["asset_id"]]

    audio_list = client.get(
        "/api/integration/dataset-versions"
        f"?workspace_id={audio_workspace['workspace_id']}"
    )
    assert audio_list.status_code == 200
    assert [item["version_id"] for item in audio_list.json()] == [
        version["version_id"]
    ]

    text_list = client.get(
        "/api/integration/dataset-versions"
        f"?workspace_id={text_workspace['workspace_id']}"
    )
    assert text_list.status_code == 200
    assert text_list.json() == []

    training_summary_response = client.get(
        f"/api/integration/dataset-versions/{version['version_id']}/training-summary"
    )
    assert training_summary_response.status_code == 200
    assert (
        training_summary_response.json()["workspace_id"]
        == audio_workspace["workspace_id"]
    )

    lineage_response = client.get(
        f"/api/integration/dataset-versions/{version['version_id']}/lineage-summary"
    )
    assert lineage_response.status_code == 200
    lineage = lineage_response.json()
    assert lineage["workspace_id"] == audio_workspace["workspace_id"]
    assert lineage["source"]["workspace_id"] == audio_workspace["workspace_id"]
    assert lineage["source"]["media_type"] == "audio"
    assert lineage["source"]["modality_distribution"] == {"audio": 1}
    assert lineage["request"]["workspace_id"] == audio_workspace["workspace_id"]
    assert lineage["request"]["export_format"] == "manifest"
    assert lineage["summary"]["modality_distribution"] == {"audio": 1}

    missing_workspace = client.post(
        "/api/integration/dataset-versions/from-current-dataset",
        json={
            "name": "missing-workspace-manifest",
            "export_format": "manifest",
            "workspace_id": "workspace_missing",
        },
    )
    assert missing_workspace.status_code == 404


def test_training_preparation_guides_generic_assets_to_dataset_versioning(
    asset_client,
):
    client, _db = asset_client
    asset = client.post(
        "/api/assets",
        json={
            "name": "conversation.txt",
            "uri": "s3://datasets/conversation.txt",
            "modality": "text",
            "source_type": "external",
            "metadata": {"language": "zh-CN"},
        },
    ).json()
    client.post(
        f"/api/assets/{asset['asset_id']}/annotations",
        json={
            "annotation_type": "intent",
            "label": "support",
            "payload": {"intent": "support"},
        },
    )

    response = client.get("/api/integration/training-preparation/summary")

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["status"] == "attention"
    assert payload["current_dataset_ready"] is True
    assert payload["generic_dataset_ready"] is True
    assert payload["recommended"]["task_type"] is None
    assert payload["recommended"]["export_format"] == "manifest"
    assert payload["next_actions"][0]["key"] == "create_dataset_version"


def test_generic_training_preparation_readiness_is_workspace_scoped(asset_client):
    client, _db = asset_client
    audio_workspace = client.post(
        "/api/assets/workspaces",
        json={"name": "Audio handoff", "description": "", "metadata": {}},
    ).json()
    text_workspace = client.post(
        "/api/assets/workspaces",
        json={"name": "Text handoff", "description": "", "metadata": {}},
    ).json()

    audio_asset = client.post(
        "/api/assets",
        json={
            "name": "handoff.wav",
            "uri": "s3://datasets/handoff.wav",
            "modality": "audio",
            "source_type": "external",
            "workspace_id": audio_workspace["workspace_id"],
            "metadata": {},
        },
    ).json()
    client.post(
        f"/api/assets/{audio_asset['asset_id']}/annotations",
        json={
            "annotation_type": "transcript",
            "label": "speech",
            "payload": {"text": "workspace scoped audio"},
        },
    )
    client.post(
        "/api/assets",
        json={
            "name": "unlabeled.txt",
            "uri": "s3://datasets/unlabeled.txt",
            "modality": "text",
            "source_type": "external",
            "workspace_id": text_workspace["workspace_id"],
            "metadata": {},
        },
    )

    audio_response = client.post(
        "/api/integration/training-preparation/readiness",
        json={
            "task_type": "generic",
            "label_map": {},
            "workspace_id": audio_workspace["workspace_id"],
        },
    )

    assert audio_response.status_code == 200, audio_response.text
    report = audio_response.json()
    assert report["task_type"] == "generic"
    assert report["workspace_id"] == audio_workspace["workspace_id"]
    assert report["ready"] is True
    assert report["minimum_samples"] == 1
    assert report["total_assets"] == 1
    assert report["annotated_assets"] == 1
    assert report["usable_samples"] == 1
    assert report["annotation_count"] == 1
    assert report["modality_distribution"] == {"audio": 1}
    assert report["annotation_type_distribution"] == {"transcript": 1}
    assert report["class_distribution"] == {"speech": 1}
    assert report["blockers"] == []

    text_response = client.post(
        "/api/integration/training-preparation/readiness",
        json={
            "task_type": "generic",
            "label_map": {},
            "workspace_id": text_workspace["workspace_id"],
        },
    )
    assert text_response.status_code == 200, text_response.text
    text_report = text_response.json()
    assert text_report["ready"] is False
    assert text_report["total_assets"] == 1
    assert text_report["annotated_assets"] == 0
    assert text_report["usable_samples"] == 0
    assert text_report["blockers"]


def test_annotation_quality_report_flags_low_confidence_ai_annotation(asset_client):
    client, _db = asset_client
    asset = client.post(
        "/api/assets",
        json={
            "name": "low-confidence.wav",
            "uri": "s3://datasets/low-confidence.wav",
            "modality": "audio",
            "source_type": "external",
            "metadata": {},
        },
    ).json()
    annotation_response = client.post(
        f"/api/assets/{asset['asset_id']}/annotations",
        json={
            "annotation_type": "transcript",
            "label": "speech",
            "payload": {"text": "machine transcript"},
            "source": "ai",
            "confidence": 0.25,
        },
    )
    assert annotation_response.status_code == 201, annotation_response.text

    response = client.get("/api/assets/annotation-quality")

    assert response.status_code == 200, response.text
    report = response.json()
    assert report["total_assets"] == 1
    assert report["annotated_assets"] == 1
    assert report["valid_assets"] == 0
    assert report["invalid_assets"] == 1
    assert report["valid_annotation_count"] == 0
    assert report["invalid_annotation_count"] == 1
    assert report["blocking_issue_count"] == 1
    assert report["issue_counts"] == {"low_confidence": 1}
    assert report["issues"] == [
        {
            "asset_id": asset["asset_id"],
            "annotation_id": annotation_response.json()["id"],
            "annotation_type": "transcript",
            "code": "low_confidence",
            "severity": "error",
            "field": "confidence",
            "message": "AI 标注置信度 0.25 低于配置下限 0.8。",
        }
    ]


def test_generic_readiness_excludes_quality_blocked_annotations(asset_client):
    client, _db = asset_client
    asset = client.post(
        "/api/assets",
        json={
            "name": "blocked-handoff.wav",
            "uri": "s3://datasets/blocked-handoff.wav",
            "modality": "audio",
            "source_type": "external",
            "metadata": {},
        },
    ).json()
    annotation_response = client.post(
        f"/api/assets/{asset['asset_id']}/annotations",
        json={
            "annotation_type": "transcript",
            "label": "speech",
            "payload": {"text": "unverified transcript"},
            "source": "ai",
            "confidence": 0.2,
        },
    )
    assert annotation_response.status_code == 201, annotation_response.text

    response = client.post(
        "/api/integration/training-preparation/readiness",
        json={"task_type": "generic", "label_map": {}},
    )

    assert response.status_code == 200, response.text
    report = response.json()
    assert report["ready"] is False
    assert report["annotated_assets"] == 1
    assert report["usable_samples"] == 0
    assert report["annotation_count"] == 0
    assert report["invalid_annotation_count"] == 1
    assert report["annotation_quality"]["invalid_assets"] == 1
    assert any("质量" in blocker for blocker in report["blockers"])


def test_batch_annotations_write_all_items_and_label_assets(asset_client):
    client, _db = asset_client
    assets = []
    for name in ("ticket-a.txt", "ticket-b.txt"):
        assets.append(
            client.post(
                "/api/assets",
                json={
                    "name": name,
                    "uri": f"s3://datasets/{name}",
                    "modality": "text",
                    "source_type": "external",
                    "metadata": {},
                },
            ).json()
        )

    response = client.post(
        "/api/assets/annotations/batch",
        json={
            "items": [
                {
                    "asset_id": asset["asset_id"],
                    "annotation": {
                        "annotation_type": "intent",
                        "label": "support",
                        "payload": {"intent": "support"},
                        "source": "human",
                    },
                }
                for asset in assets
            ]
        },
    )

    assert response.status_code == 201, response.text
    payload = response.json()
    assert payload["status"] == "completed"
    assert payload["count"] == 2
    assert [item["asset_id"] for item in payload["annotations"]] == [
        asset["asset_id"] for asset in assets
    ]
    assert all(item["version"] == 1 for item in payload["annotations"])
    for asset in assets:
        assert client.get(f"/api/assets/{asset['asset_id']}").json()["status"] == "labeled"
        annotations = client.get(
            f"/api/assets/{asset['asset_id']}/annotations"
        ).json()
        assert len(annotations) == 1
        assert annotations[0]["payload"] == {"intent": "support"}


def test_batch_annotations_roll_back_when_any_asset_is_missing(asset_client):
    client, _db = asset_client
    asset = client.post(
        "/api/assets",
        json={
            "name": "atomic-ticket.txt",
            "uri": "s3://datasets/atomic-ticket.txt",
            "modality": "text",
            "source_type": "external",
            "metadata": {},
        },
    ).json()

    response = client.post(
        "/api/assets/annotations/batch",
        json={
            "items": [
                {
                    "asset_id": asset["asset_id"],
                    "annotation": {
                        "annotation_type": "intent",
                        "label": "support",
                        "payload": {"intent": "support"},
                    },
                },
                {
                    "asset_id": "asset_missing",
                    "annotation": {
                        "annotation_type": "intent",
                        "label": "billing",
                        "payload": {"intent": "billing"},
                    },
                },
            ]
        },
    )

    assert response.status_code == 404
    assert "asset_missing" in response.json()["detail"]
    assert client.get(
        f"/api/assets/{asset['asset_id']}/annotations"
    ).json() == []
    assert client.get(f"/api/assets/{asset['asset_id']}").json()["status"] == "collected"


def test_training_preparation_prefers_task_specific_export_for_ready_images(
    asset_client,
    tmp_path,
):
    client, db = asset_client
    image_path = tmp_path / "detector-sample.jpg"
    image_path.write_bytes(b"image bytes")
    image_id = db.add_image(image_path.name, str(image_path))
    db.save_annotations(
        image_id,
        "detection",
        [
            {
                "label": "object",
                "box": [0.1, 0.1, 0.8, 0.8],
                "confidence": 1.0,
            }
        ],
    )
    client.app.state.config.values["training_preparation.export_formats"] = [
        "manifest",
        "yolo",
    ]

    response = client.get("/api/integration/training-preparation/summary")

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["tasks"][1]["task_type"] == "detection"
    assert payload["tasks"][1]["ready"] is True
    assert payload["recommended"]["task_type"] == "detection"
    assert payload["recommended"]["export_format"] == "yolo"


def test_generic_asset_status_transitions_are_config_driven(asset_client):
    client, _db = asset_client
    asset = client.post(
        "/api/assets",
        json={
            "name": "raw-transcript.txt",
            "uri": "s3://datasets/raw-transcript.txt",
            "modality": "text",
            "source_type": "external",
            "metadata": {},
        },
    ).json()

    processing_response = client.patch(
        f"/api/assets/{asset['asset_id']}/status",
        json={"status": "processing"},
    )

    assert processing_response.status_code == 200
    assert processing_response.json()["status"] == "processing"
    assert processing_response.json()["lifecycle_stage"] == "processing"

    rejected_response = client.patch(
        f"/api/assets/{asset['asset_id']}/status",
        json={"status": "exported"},
    )
    assert rejected_response.status_code == 409
    assert "transition" in rejected_response.json()["detail"].lower()


def test_generic_processing_result_creates_traceable_derived_asset(asset_client):
    client, _db = asset_client
    parent = client.post(
        "/api/assets",
        json={
            "name": "raw-notes.txt",
            "uri": "s3://datasets/raw-notes.txt",
            "modality": "text",
            "source_type": "external",
            "metadata": {"language": "zh-CN"},
        },
    ).json()

    response = client.post(
        f"/api/assets/{parent['asset_id']}/derivations",
        json={
            "name": "normalized-notes.txt",
            "uri": "s3://datasets/processed/normalized-notes.txt",
            "modality": "text",
            "mime_type": "text/plain",
            "metadata": {"encoding": "utf-8"},
            "operation": {
                "name": "normalize_text",
                "version": "1.0",
                "parameters": {"lowercase": True, "trim_whitespace": True},
                "metrics": {"character_count": 128},
            },
        },
    )

    assert response.status_code == 201, response.text
    derived = response.json()
    assert derived["parent_asset_id"] == parent["asset_id"]
    assert derived["source_type"] == "processor"
    assert derived["source_ref"] == parent["asset_id"]
    assert derived["status"] == "ready"
    assert derived["lifecycle_stage"] == "annotation"
    assert derived["metadata"]["processing"]["name"] == "normalize_text"
    assert derived["metadata"]["processing"]["parameters"]["lowercase"] is True

    child_lineage_response = client.get(
        f"/api/assets/{derived['asset_id']}/lineage"
    )
    assert child_lineage_response.status_code == 200
    child_lineage = child_lineage_response.json()
    assert child_lineage["asset"]["asset_id"] == derived["asset_id"]
    assert [item["asset_id"] for item in child_lineage["ancestors"]] == [
        parent["asset_id"]
    ]
    assert child_lineage["descendants"] == []

    parent_lineage_response = client.get(
        f"/api/assets/{parent['asset_id']}/lineage"
    )
    assert parent_lineage_response.status_code == 200
    assert [
        item["asset_id"]
        for item in parent_lineage_response.json()["descendants"]
    ] == [derived["asset_id"]]


def test_asset_processing_job_claim_and_completion_lifecycle(asset_client):
    client, _db = asset_client
    source = client.post(
        "/api/assets",
        json={
            "name": "raw-audio.wav",
            "uri": "s3://datasets/raw-audio.wav",
            "modality": "audio",
            "source_type": "external",
            "metadata": {},
        },
    ).json()

    create_response = client.post(
        f"/api/assets/{source['asset_id']}/processing-jobs",
        json={
            "operation": {
                "name": "denoise_audio",
                "version": "2.1",
                "parameters": {"strength": 0.35},
            },
            "priority": 25,
        },
    )

    assert create_response.status_code == 201, create_response.text
    job = create_response.json()
    assert job["job_id"].startswith("process_")
    assert job["asset_id"] == source["asset_id"]
    assert job["status"] == "queued"
    assert job["operator_name"] == "denoise_audio"
    assert job["parameters"] == {"strength": 0.35}
    assert job["priority"] == 25
    assert client.get(f"/api/assets/{source['asset_id']}").json()["status"] == "processing"

    claim_response = client.post(
        "/api/assets/processing-jobs/claim",
        json={"worker_id": "audio-worker-1", "operator_name": "denoise_audio"},
    )
    assert claim_response.status_code == 200, claim_response.text
    claimed = claim_response.json()
    assert claimed["job_id"] == job["job_id"]
    assert claimed["status"] == "running"
    assert claimed["worker_id"] == "audio-worker-1"
    assert claimed["claimed_at"]

    no_more_response = client.post(
        "/api/assets/processing-jobs/claim",
        json={"worker_id": "audio-worker-2", "operator_name": "denoise_audio"},
    )
    assert no_more_response.status_code == 404

    derived = client.post(
        f"/api/assets/{source['asset_id']}/derivations",
        json={
            "name": "denoised-audio.wav",
            "uri": "s3://datasets/processed/denoised-audio.wav",
            "modality": "audio",
            "metadata": {},
            "operation": {
                "name": "denoise_audio",
                "version": "2.1",
                "parameters": {"strength": 0.35},
                "metrics": {"snr_gain": 4.2},
            },
        },
    ).json()

    wrong_worker_response = client.post(
        f"/api/assets/processing-jobs/{job['job_id']}/complete",
        json={
            "worker_id": "audio-worker-2",
            "output_asset_id": derived["asset_id"],
            "metrics": {"snr_gain": 4.2},
        },
    )
    assert wrong_worker_response.status_code == 409

    complete_response = client.post(
        f"/api/assets/processing-jobs/{job['job_id']}/complete",
        json={
            "worker_id": "audio-worker-1",
            "output_asset_id": derived["asset_id"],
            "metrics": {"snr_gain": 4.2},
        },
    )
    assert complete_response.status_code == 200, complete_response.text
    completed = complete_response.json()
    assert completed["status"] == "completed"
    assert completed["output_asset_id"] == derived["asset_id"]
    assert completed["metrics"] == {"snr_gain": 4.2}
    assert completed["completed_at"]
    assert client.get(f"/api/assets/{source['asset_id']}").json()["status"] == "collected"

    repeated_complete_response = client.post(
        f"/api/assets/processing-jobs/{job['job_id']}/complete",
        json={
            "worker_id": "audio-worker-1",
            "output_asset_id": derived["asset_id"],
            "metrics": {"snr_gain": 4.2},
        },
    )
    assert repeated_complete_response.status_code == 200
    assert repeated_complete_response.json()["status"] == "completed"
    assert repeated_complete_response.json()["output_asset_id"] == derived["asset_id"]

    list_response = client.get(
        f"/api/assets/processing-jobs?asset_id={source['asset_id']}"
    )
    assert list_response.status_code == 200
    assert [item["job_id"] for item in list_response.json()["items"]] == [job["job_id"]]


def test_asset_processing_job_failure_restores_source_status(asset_client):
    client, _db = asset_client
    source = client.post(
        "/api/assets",
        json={
            "name": "raw-document.pdf",
            "uri": "s3://datasets/raw-document.pdf",
            "modality": "document",
            "source_type": "external",
            "metadata": {},
        },
    ).json()
    job = client.post(
        f"/api/assets/{source['asset_id']}/processing-jobs",
        json={
            "operation": {
                "name": "extract_text",
                "parameters": {"language": "zh"},
            }
        },
    ).json()
    client.post(
        "/api/assets/processing-jobs/claim",
        json={"worker_id": "document-worker", "operator_name": "extract_text"},
    )

    fail_response = client.post(
        f"/api/assets/processing-jobs/{job['job_id']}/fail",
        json={
            "worker_id": "document-worker",
            "message": "OCR provider unavailable",
            "details": {"retryable": True, "provider": "external-ocr"},
        },
    )

    assert fail_response.status_code == 200, fail_response.text
    failed = fail_response.json()
    assert failed["status"] == "failed"
    assert failed["message"] == "OCR provider unavailable"
    assert failed["error_details"] == {
        "provider": "external-ocr",
        "retryable": True,
    }
    assert client.get(f"/api/assets/{source['asset_id']}").json()["status"] == "collected"


def test_failed_asset_processing_job_can_be_manually_requeued_with_audit_event(
    asset_client,
):
    client, _db = asset_client
    source = client.post(
        "/api/assets",
        json={
            "name": "retry-document.pdf",
            "uri": "s3://datasets/retry-document.pdf",
            "modality": "document",
            "source_type": "external",
            "metadata": {},
        },
    ).json()
    job = client.post(
        f"/api/assets/{source['asset_id']}/processing-jobs",
        json={
            "operation": {
                "name": "extract_text",
                "parameters": {"language": "zh"},
            },
            "max_attempts": 2,
        },
    ).json()
    client.post(
        "/api/assets/processing-jobs/claim",
        json={"worker_id": "retry-worker", "operator_name": "extract_text"},
    )
    client.post(
        f"/api/assets/processing-jobs/{job['job_id']}/fail",
        json={
            "worker_id": "retry-worker",
            "message": "Temporary OCR failure",
            "details": {"retryable": True},
        },
    )

    retry_response = client.post(
        f"/api/assets/processing-jobs/{job['job_id']}/retry"
    )

    assert retry_response.status_code == 200, retry_response.text
    retried = retry_response.json()
    assert retried["job_id"] == job["job_id"]
    assert retried["status"] == "queued"
    assert retried["attempt_count"] == 0
    assert retried["max_attempts"] == 2
    assert retried["worker_id"] is None
    assert retried["error_details"] == {}
    assert retried["completed_at"] is None
    assert client.get(f"/api/assets/{source['asset_id']}").json()["status"] == "processing"

    events = client.get(
        f"/api/assets/processing-jobs/{job['job_id']}/events"
    ).json()["items"]
    assert [item["event_type"] for item in events] == [
        "queued",
        "claimed",
        "failed",
        "manual_retry_queued",
    ]
    assert events[-1]["details"]["previous_attempt_count"] == 1

    claimed_again = client.post(
        "/api/assets/processing-jobs/claim",
        json={"worker_id": "retry-worker-2", "operator_name": "extract_text"},
    ).json()
    assert claimed_again["job_id"] == job["job_id"]
    assert claimed_again["attempt_count"] == 1


def test_processing_job_retry_rejects_non_failed_job(asset_client):
    client, _db = asset_client
    source = client.post(
        "/api/assets",
        json={
            "name": "queued-document.pdf",
            "uri": "s3://datasets/queued-document.pdf",
            "modality": "document",
            "source_type": "external",
            "metadata": {},
        },
    ).json()
    job = client.post(
        f"/api/assets/{source['asset_id']}/processing-jobs",
        json={
            "operation": {
                "name": "extract_text",
                "parameters": {"language": "zh"},
            }
        },
    ).json()

    response = client.post(
        f"/api/assets/processing-jobs/{job['job_id']}/retry"
    )

    assert response.status_code == 409
    assert "failed" in response.json()["detail"].lower()


def test_asset_processing_job_rejects_parallel_active_job(asset_client):
    client, _db = asset_client
    source = client.post(
        "/api/assets",
        json={
            "name": "sensor-frame.bin",
            "uri": "s3://datasets/sensor-frame.bin",
            "modality": "binary",
            "source_type": "sensor",
            "metadata": {},
        },
    ).json()
    payload = {
        "operation": {
            "name": "decode_sensor_frame",
            "parameters": {},
        }
    }

    first_response = client.post(
        f"/api/assets/{source['asset_id']}/processing-jobs",
        json=payload,
    )
    second_response = client.post(
        f"/api/assets/{source['asset_id']}/processing-jobs",
        json=payload,
    )

    assert first_response.status_code == 201
    assert second_response.status_code == 409
    assert "active" in second_response.json()["detail"].lower()


def test_asset_processing_job_heartbeat_extends_worker_lease(asset_client):
    client, _db = asset_client
    source = client.post(
        "/api/assets",
        json={
            "name": "long-running-recording.flac",
            "uri": "s3://datasets/long-running-recording.flac",
            "modality": "audio",
            "source_type": "external",
            "metadata": {},
        },
    ).json()
    job = client.post(
        f"/api/assets/{source['asset_id']}/processing-jobs",
        json={
            "operation": {"name": "transcribe", "parameters": {}},
            "max_attempts": 4,
        },
    ).json()

    assert job["attempt_count"] == 0
    assert job["max_attempts"] == 4
    assert job["lease_expires_at"] is None

    claimed_response = client.post(
        "/api/assets/processing-jobs/claim",
        json={
            "worker_id": "speech-worker-1",
            "operator_name": "transcribe",
            "lease_seconds": 30,
        },
    )
    assert claimed_response.status_code == 200, claimed_response.text
    claimed = claimed_response.json()
    assert claimed["attempt_count"] == 1
    assert claimed["heartbeat_at"]
    assert claimed["lease_expires_at"]

    wrong_worker = client.post(
        f"/api/assets/processing-jobs/{job['job_id']}/heartbeat",
        json={"worker_id": "speech-worker-2", "lease_seconds": 120},
    )
    assert wrong_worker.status_code == 409

    heartbeat_response = client.post(
        f"/api/assets/processing-jobs/{job['job_id']}/heartbeat",
        json={"worker_id": "speech-worker-1", "lease_seconds": 120},
    )
    assert heartbeat_response.status_code == 200, heartbeat_response.text
    heartbeat = heartbeat_response.json()
    assert heartbeat["status"] == "running"
    assert heartbeat["worker_id"] == "speech-worker-1"
    assert datetime.datetime.fromisoformat(
        heartbeat["lease_expires_at"]
    ) > datetime.datetime.fromisoformat(claimed["lease_expires_at"])


def test_asset_processing_job_events_trace_lifecycle_timeline(asset_client):
    client, _db = asset_client
    source = client.post(
        "/api/assets",
        json={
            "name": "audited-audio.wav",
            "uri": "s3://datasets/audited-audio.wav",
            "modality": "audio",
            "source_type": "external",
            "metadata": {},
        },
    ).json()
    job_response = client.post(
        f"/api/assets/{source['asset_id']}/processing-jobs",
        json={
            "operation": {
                "name": "denoise_audio",
                "parameters": {"strength": 0.4},
            },
            "priority": 10,
        },
    )
    assert job_response.status_code == 201, job_response.text
    job = job_response.json()

    queued_events_response = client.get(
        f"/api/assets/processing-jobs/{job['job_id']}/events"
    )
    assert queued_events_response.status_code == 200, queued_events_response.text
    queued_events = queued_events_response.json()
    assert queued_events["count"] == 1
    assert queued_events["items"][0]["event_type"] == "queued"
    assert queued_events["items"][0]["details"]["status"] == "queued"
    assert queued_events["items"][0]["details"]["operator_name"] == "denoise_audio"

    claim_response = client.post(
        "/api/assets/processing-jobs/claim",
        json={
            "worker_id": "event-worker",
            "operator_name": "denoise_audio",
            "lease_seconds": 30,
        },
    )
    assert claim_response.status_code == 200, claim_response.text
    claimed = claim_response.json()

    heartbeat_response = client.post(
        f"/api/assets/processing-jobs/{job['job_id']}/heartbeat",
        json={"worker_id": "event-worker", "lease_seconds": 120},
    )
    assert heartbeat_response.status_code == 200, heartbeat_response.text
    heartbeat = heartbeat_response.json()

    derived = client.post(
        f"/api/assets/{source['asset_id']}/derivations",
        json={
            "name": "audited-audio-denoised.wav",
            "uri": "s3://datasets/audited-audio-denoised.wav",
            "modality": "audio",
            "metadata": {},
            "operation": {
                "name": "denoise_audio",
                "version": "2.1",
                "parameters": {"strength": 0.4},
                "metrics": {"snr_gain": 3.7},
            },
        },
    ).json()
    complete_response = client.post(
        f"/api/assets/processing-jobs/{job['job_id']}/complete",
        json={
            "worker_id": "event-worker",
            "output_asset_id": derived["asset_id"],
            "metrics": {"snr_gain": 3.7},
        },
    )
    assert complete_response.status_code == 200, complete_response.text

    events_response = client.get(
        f"/api/assets/processing-jobs/{job['job_id']}/events"
    )

    assert events_response.status_code == 200, events_response.text
    payload = events_response.json()
    assert payload["count"] == 4
    assert payload["limit"] == 50
    assert [item["event_type"] for item in payload["items"]] == [
        "queued",
        "claimed",
        "heartbeat",
        "completed",
    ]
    assert all(item["job_id"] == job["job_id"] for item in payload["items"])
    assert all(item["event_id"].startswith("event_") for item in payload["items"])
    assert all(item["created_at"] for item in payload["items"])
    claimed_event = payload["items"][1]
    assert claimed_event["worker_id"] == "event-worker"
    assert claimed_event["details"]["attempt_count"] == claimed["attempt_count"]
    assert claimed_event["details"]["lease_expires_at"] == claimed["lease_expires_at"]
    heartbeat_event = payload["items"][2]
    assert heartbeat_event["details"]["lease_expires_at"] == heartbeat["lease_expires_at"]
    completed_event = payload["items"][3]
    assert completed_event["details"]["output_asset_id"] == derived["asset_id"]
    assert completed_event["details"]["metrics"] == {"snr_gain": 3.7}

    missing_response = client.get("/api/assets/processing-jobs/missing/events")
    assert missing_response.status_code == 404


def test_processing_operator_registry_filters_and_validates_jobs(asset_client):
    client, _db = asset_client
    source = client.post(
        "/api/assets",
        json={
            "name": "podcast.wav",
            "uri": "s3://datasets/podcast.wav",
            "modality": "audio",
            "source_type": "external",
            "metadata": {},
        },
    ).json()

    list_response = client.get(
        "/api/assets/processing-operators?modality=audio"
    )
    assert list_response.status_code == 200, list_response.text
    payload = list_response.json()
    assert payload["allow_unregistered"] is False
    assert [item["name"] for item in payload["items"]] == [
        "denoise_audio",
        "transcribe",
    ]
    assert payload["items"][0]["parameter_defaults"] == {"strength": 0.25}
    assert payload["items"][0]["output_modalities"] == ["audio"]

    create_response = client.post(
        f"/api/assets/{source['asset_id']}/processing-jobs",
        json={
            "operation": {
                "name": "denoise_audio",
                "parameters": {},
            }
        },
    )
    assert create_response.status_code == 201, create_response.text
    assert create_response.json()["operator_version"] == "2.1"
    assert create_response.json()["parameters"] == {"strength": 0.25}

    wrong_modality = client.post(
        f"/api/assets/{source['asset_id']}/processing-jobs",
        json={
            "operation": {
                "name": "extract_text",
                "parameters": {"language": "zh"},
            }
        },
    )
    assert wrong_modality.status_code == 400
    assert "modality" in wrong_modality.json()["detail"].lower()

    invalid_parameters = client.post(
        f"/api/assets/{source['asset_id']}/processing-jobs",
        json={
            "operation": {
                "name": "denoise_audio",
                "parameters": {"strength": 2},
            }
        },
    )
    assert invalid_parameters.status_code == 400
    assert "parameters" in invalid_parameters.json()["detail"].lower()

    unknown_operator = client.post(
        f"/api/assets/{source['asset_id']}/processing-jobs",
        json={
            "operation": {
                "name": "unknown_audio_operator",
                "parameters": {},
            }
        },
    )
    assert unknown_operator.status_code == 400
    assert "registered" in unknown_operator.json()["detail"].lower()


def test_processing_worker_directory_controls_registered_worker_claims(asset_client):
    client, db = asset_client
    db.config.values["assets.processing_workers.require_registered_workers"] = True
    source = client.post(
        "/api/assets",
        json={
            "name": "worker-match.wav",
            "uri": "s3://datasets/worker-match.wav",
            "modality": "audio",
            "source_type": "external",
            "metadata": {},
        },
    ).json()
    job = client.post(
        f"/api/assets/{source['asset_id']}/processing-jobs",
        json={
            "operation": {
                "name": "denoise_audio",
                "parameters": {"strength": 0.2},
            }
        },
    ).json()

    unregistered_claim = client.post(
        "/api/assets/processing-jobs/claim",
        json={"worker_id": "audio-worker", "operator_name": "denoise_audio"},
    )
    assert unregistered_claim.status_code == 409
    assert "registered" in unregistered_claim.json()["detail"].lower()

    register_response = client.post(
        "/api/assets/processing-workers/register",
        json={
            "worker_id": "audio-worker",
            "display_name": "Audio Worker",
            "operators": ["denoise_audio"],
            "modalities": ["audio"],
            "metadata": {"host": "edge-1"},
        },
    )
    assert register_response.status_code == 200, register_response.text
    registered = register_response.json()
    assert registered["status"] == "online"
    assert registered["operators"] == ["denoise_audio"]

    wrong_capability_claim = client.post(
        "/api/assets/processing-jobs/claim",
        json={"worker_id": "audio-worker", "operator_name": "extract_text"},
    )
    assert wrong_capability_claim.status_code == 409
    assert "capability" in wrong_capability_claim.json()["detail"].lower()

    claim_response = client.post(
        "/api/assets/processing-jobs/claim",
        json={"worker_id": "audio-worker", "operator_name": "denoise_audio"},
    )
    assert claim_response.status_code == 200, claim_response.text
    assert claim_response.json()["job_id"] == job["job_id"]

    list_response = client.get(
        "/api/assets/processing-workers?operator_name=denoise_audio"
    )
    assert list_response.status_code == 200
    worker_summary = list_response.json()
    assert worker_summary["count"] == 1
    assert worker_summary["online_count"] == 1
    assert worker_summary["offline_count"] == 0
    assert worker_summary["items"][0]["active_job_id"] == job["job_id"]

    session = db.Session()
    worker = session.query(AssetProcessingWorkerModel).filter_by(
        worker_id="audio-worker"
    ).one()
    worker.last_seen_at = datetime.datetime.utcnow() - datetime.timedelta(seconds=120)
    session.commit()
    db.Session.remove()

    stale_claim = client.post(
        "/api/assets/processing-jobs/claim",
        json={"worker_id": "audio-worker", "operator_name": "denoise_audio"},
    )
    assert stale_claim.status_code == 409
    assert "offline" in stale_claim.json()["detail"].lower()

    heartbeat_response = client.post(
        "/api/assets/processing-workers/audio-worker/heartbeat",
        json={"active_job_id": job["job_id"]},
    )
    assert heartbeat_response.status_code == 200, heartbeat_response.text
    assert heartbeat_response.json()["status"] == "online"


def test_processing_job_summary_reports_backlog_risk_and_worker_coverage(
    asset_client,
):
    client, db = asset_client
    register_response = client.post(
        "/api/assets/processing-workers/register",
        json={
            "worker_id": "audio-summary-worker",
            "display_name": "Audio Summary Worker",
            "operators": ["denoise_audio"],
            "modalities": ["audio"],
            "metadata": {},
        },
    )
    assert register_response.status_code == 200, register_response.text

    audio_source = client.post(
        "/api/assets",
        json={
            "name": "summary-audio.wav",
            "uri": "s3://datasets/summary-audio.wav",
            "modality": "audio",
            "source_type": "external",
            "metadata": {},
        },
    ).json()
    audio_job = client.post(
        f"/api/assets/{audio_source['asset_id']}/processing-jobs",
        json={
            "operation": {
                "name": "denoise_audio",
                "parameters": {"strength": 0.3},
            }
        },
    ).json()

    document_source = client.post(
        "/api/assets",
        json={
            "name": "summary-document.pdf",
            "uri": "s3://datasets/summary-document.pdf",
            "modality": "document",
            "source_type": "external",
            "metadata": {},
        },
    ).json()
    document_job = client.post(
        f"/api/assets/{document_source['asset_id']}/processing-jobs",
        json={
            "operation": {
                "name": "extract_text",
                "parameters": {"language": "zh"},
            }
        },
    ).json()

    failed_source = client.post(
        "/api/assets",
        json={
            "name": "summary-frame.bin",
            "uri": "s3://datasets/summary-frame.bin",
            "modality": "binary",
            "source_type": "sensor",
            "metadata": {},
        },
    ).json()
    failed_job = client.post(
        f"/api/assets/{failed_source['asset_id']}/processing-jobs",
        json={
            "operation": {
                "name": "decode_sensor_frame",
                "parameters": {},
            }
        },
    ).json()
    client.post(
        "/api/assets/processing-jobs/claim",
        json={
            "worker_id": "binary-summary-worker",
            "operator_name": "decode_sensor_frame",
        },
    )
    fail_response = client.post(
        f"/api/assets/processing-jobs/{failed_job['job_id']}/fail",
        json={
            "worker_id": "binary-summary-worker",
            "message": "decoder unavailable",
            "details": {},
        },
    )
    assert fail_response.status_code == 200, fail_response.text

    table_source = client.post(
        "/api/assets",
        json={
            "name": "summary-table.parquet",
            "uri": "s3://datasets/summary-table.parquet",
            "modality": "table",
            "source_type": "sensor",
            "metadata": {},
        },
    ).json()
    table_job = client.post(
        f"/api/assets/{table_source['asset_id']}/processing-jobs",
        json={
            "operation": {
                "name": "normalize_table",
                "parameters": {},
            }
        },
    ).json()
    claim_response = client.post(
        "/api/assets/processing-jobs/claim",
        json={
            "worker_id": "table-summary-worker",
            "operator_name": "normalize_table",
            "lease_seconds": 30,
        },
    )
    assert claim_response.status_code == 200, claim_response.text

    session = db.Session()
    try:
        old_document_row = session.query(AssetProcessingJobModel).filter_by(
            job_id=document_job["job_id"]
        ).one()
        old_document_row.created_at = (
            datetime.datetime.utcnow() - datetime.timedelta(seconds=90)
        )
        stale_table_row = session.query(AssetProcessingJobModel).filter_by(
            job_id=table_job["job_id"]
        ).one()
        stale_table_row.lease_expires_at = (
            datetime.datetime.utcnow() - datetime.timedelta(seconds=1)
        )
        session.commit()
    finally:
        db.Session.remove()

    summary_response = client.get("/api/assets/processing-jobs/summary")

    assert summary_response.status_code == 200, summary_response.text
    summary = summary_response.json()
    assert summary["total_count"] == 4
    assert summary["status_counts"] == {
        "queued": 2,
        "running": 1,
        "completed": 0,
        "failed": 1,
    }
    assert summary["queued_count"] == 2
    assert summary["running_count"] == 1
    assert summary["failed_count"] == 1
    assert summary["stale_running_count"] == 1
    assert summary["oldest_queued_age_seconds"] >= 80
    assert summary["registered_worker_count"] == 1
    assert summary["online_worker_count"] == 1
    assert summary["offline_worker_count"] == 0
    assert summary["covered_queued_count"] == 1
    assert summary["uncovered_queued_count"] == 1
    assert summary["coverage_gaps"] == [
        {
            "operator_name": "extract_text",
            "modality": "document",
            "queued_count": 1,
            "online_worker_count": 0,
        }
    ]
    assert summary["queued_operator_counts"] == [
        {
            "operator_name": "extract_text",
            "modality": "document",
            "queued_count": 1,
        },
        {
            "operator_name": "denoise_audio",
            "modality": "audio",
            "queued_count": 1,
        },
    ]
    assert summary["generated_at"]
    assert audio_job["status"] == "queued"


def test_asset_processing_job_reclaims_expired_lease_then_fails_when_exhausted(
    asset_client,
):
    client, db = asset_client
    source = client.post(
        "/api/assets",
        json={
            "name": "telemetry.parquet",
            "uri": "s3://datasets/telemetry.parquet",
            "modality": "table",
            "source_type": "sensor",
            "metadata": {},
        },
    ).json()
    job = client.post(
        f"/api/assets/{source['asset_id']}/processing-jobs",
        json={
            "operation": {"name": "normalize_table", "parameters": {}},
            "max_attempts": 2,
        },
    ).json()
    first_claim = client.post(
        "/api/assets/processing-jobs/claim",
        json={"worker_id": "table-worker-1", "lease_seconds": 30},
    )
    assert first_claim.status_code == 200

    session = db.Session()
    row = session.query(AssetProcessingJobModel).filter_by(job_id=job["job_id"]).one()
    row.lease_expires_at = datetime.datetime.utcnow() - datetime.timedelta(seconds=1)
    session.commit()
    db.Session.remove()

    late_heartbeat = client.post(
        f"/api/assets/processing-jobs/{job['job_id']}/heartbeat",
        json={"worker_id": "table-worker-1", "lease_seconds": 30},
    )
    assert late_heartbeat.status_code == 409

    second_claim_response = client.post(
        "/api/assets/processing-jobs/claim",
        json={"worker_id": "table-worker-2", "lease_seconds": 30},
    )
    assert second_claim_response.status_code == 200, second_claim_response.text
    second_claim = second_claim_response.json()
    assert second_claim["job_id"] == job["job_id"]
    assert second_claim["attempt_count"] == 2
    assert second_claim["worker_id"] == "table-worker-2"

    stale_worker_complete = client.post(
        f"/api/assets/processing-jobs/{job['job_id']}/complete",
        json={
            "worker_id": "table-worker-1",
            "output_asset_id": source["asset_id"],
            "metrics": {},
        },
    )
    assert stale_worker_complete.status_code == 409

    session = db.Session()
    row = session.query(AssetProcessingJobModel).filter_by(job_id=job["job_id"]).one()
    row.lease_expires_at = datetime.datetime.utcnow() - datetime.timedelta(seconds=1)
    session.commit()
    db.Session.remove()

    exhausted_claim = client.post(
        "/api/assets/processing-jobs/claim",
        json={"worker_id": "table-worker-3", "lease_seconds": 30},
    )
    assert exhausted_claim.status_code == 404

    exhausted = client.get(
        f"/api/assets/processing-jobs/{job['job_id']}"
    ).json()
    assert exhausted["status"] == "failed"
    assert exhausted["attempt_count"] == 2
    assert exhausted["completed_at"]
    assert exhausted["lease_expires_at"] is None
    assert exhausted["error_details"]["reason"] == "lease_expired"
    assert client.get(f"/api/assets/{source['asset_id']}").json()["status"] == "collected"

    events_response = client.get(
        f"/api/assets/processing-jobs/{job['job_id']}/events"
    )
    assert events_response.status_code == 200, events_response.text
    assert [item["event_type"] for item in events_response.json()["items"]] == [
        "queued",
        "claimed",
        "lease_expired_requeued",
        "claimed",
        "lease_expired_failed",
    ]
    assert events_response.json()["items"][2]["details"]["expired_worker_id"] == "table-worker-1"
    assert events_response.json()["items"][4]["details"]["expired_worker_id"] == "table-worker-2"


def test_expired_processing_jobs_can_be_recovered_without_another_worker_claim(
    asset_client,
):
    client, db = asset_client
    source = client.post(
        "/api/assets",
        json={
            "name": "orphaned-telemetry.parquet",
            "uri": "s3://datasets/orphaned-telemetry.parquet",
            "modality": "table",
            "source_type": "sensor",
            "metadata": {},
        },
    ).json()
    job = client.post(
        f"/api/assets/{source['asset_id']}/processing-jobs",
        json={
            "operation": {"name": "normalize_table", "parameters": {}},
            "max_attempts": 1,
        },
    ).json()
    claim = client.post(
        "/api/assets/processing-jobs/claim",
        json={"worker_id": "disconnected-table-worker", "lease_seconds": 30},
    )
    assert claim.status_code == 200, claim.text

    session = db.Session()
    row = session.query(AssetProcessingJobModel).filter_by(job_id=job["job_id"]).one()
    row.lease_expires_at = datetime.datetime.utcnow() - datetime.timedelta(seconds=1)
    session.commit()
    db.Session.remove()

    recovery_response = client.post("/api/assets/processing-jobs/recover-expired")
    assert recovery_response.status_code == 200, recovery_response.text
    recovery = recovery_response.json()
    assert recovery["status"] == "completed"
    assert recovery["recovered_count"] == 1
    assert recovery["requeued_count"] == 0
    assert recovery["failed_count"] == 1
    assert recovery["limit"] == 100
    assert recovery["scanned_at"]

    recovered_job = client.get(
        f"/api/assets/processing-jobs/{job['job_id']}"
    ).json()
    assert recovered_job["status"] == "failed"
    assert recovered_job["lease_expires_at"] is None
    assert recovered_job["error_details"]["reason"] == "lease_expired"
    assert client.get(f"/api/assets/{source['asset_id']}").json()["status"] == "collected"

    second_recovery = client.post("/api/assets/processing-jobs/recover-expired")
    assert second_recovery.status_code == 200, second_recovery.text
    assert second_recovery.json()["recovered_count"] == 0

    events = client.get(
        f"/api/assets/processing-jobs/{job['job_id']}/events"
    ).json()["items"]
    assert [item["event_type"] for item in events] == [
        "queued",
        "claimed",
        "lease_expired_failed",
    ]


def _enable_text_local_processing(db, output_dir: Path) -> None:
    db.config.values.update({
        "assets.local_processing.enabled": True,
        "assets.local_processing.worker_id": "local-text-worker",
        "assets.local_processing.display_name": "Local Text Worker",
        "assets.local_processing.output_dir": str(output_dir),
        "assets.local_processing.default_batch_limit": 2,
        "assets.local_processing.max_batch_limit": 5,
        "assets.local_processing.max_batch_run_seconds": 300.0,
        "assets.local_processing.operator_bindings": {
            "normalize_text": {
                "kind": "text_normalize",
                "output_modality": "text",
                "output_mime_type": "text/plain",
                "output_extension": ".txt",
                "output_name_suffix": "normalized",
                "output_filename_template": "{source_stem}.{suffix}.{job_id}{extension}",
                "encoding": "utf-8",
                "read_errors": "strict",
                "ensure_trailing_newline": True,
                "max_input_bytes": 1024,
                "metadata_key": "local_processing",
            }
        },
    })
    db.config.values["assets.processing_operator_registry.operators"].append({
        "name": "normalize_text",
        "version": "1.0",
        "label": "Normalize text",
        "category": "normalization",
        "input_modalities": ["text"],
        "output_modalities": ["text"],
        "enabled": True,
        "parameter_schema": {
            "type": "object",
            "properties": {
                "trim_trailing_whitespace": {"type": "boolean", "default": True},
                "collapse_blank_lines": {"type": "boolean", "default": True},
            },
            "additionalProperties": False,
        },
    })


def _create_text_processing_job(
    client,
    source_path: Path,
    *,
    content: str = " Hello  \r\n\r\nWorld   \r\n",
):
    source_path.write_text(content, encoding="utf-8")
    source_response = client.post(
        "/api/assets",
        json={
            "name": source_path.name,
            "uri": str(source_path),
            "modality": "text",
            "mime_type": "text/plain",
            "source_type": "upload",
            "status": "ready",
            "metadata": {},
        },
    )
    assert source_response.status_code == 201, source_response.text
    source = source_response.json()
    job_response = client.post(
        f"/api/assets/{source['asset_id']}/processing-jobs",
        json={
            "operation": {
                "name": "normalize_text",
                "parameters": {},
            }
        },
    )
    assert job_response.status_code == 201, job_response.text
    return source, job_response.json()


def test_processing_jobs_can_be_created_for_selected_assets_in_batch(
    asset_client,
    tmp_path,
):
    client, db = asset_client
    _enable_text_local_processing(db, tmp_path / "local_processing_outputs")
    db.config.values["assets.processing_jobs.batch_create_limit"] = 2
    sources = []
    for index in range(3):
        source_path = tmp_path / f"batch-source-{index}.txt"
        source_path.write_text(f" Training sample {index} \n", encoding="utf-8")
        response = client.post(
            "/api/assets",
            json={
                "name": source_path.name,
                "uri": str(source_path),
                "modality": "text",
                "mime_type": "text/plain",
                "source_type": "upload",
                "status": "ready",
                "metadata": {},
            },
        )
        assert response.status_code == 201, response.text
        sources.append(response.json())
    active_response = client.post(
        f"/api/assets/{sources[1]['asset_id']}/processing-jobs",
        json={
            "operation": {
                "name": "normalize_text",
                "parameters": {},
            }
        },
    )
    assert active_response.status_code == 201, active_response.text

    batch_response = client.post(
        "/api/assets/processing-jobs/batch",
        json={
            "asset_ids": [sources[0]["asset_id"], sources[1]["asset_id"]],
            "operation": {
                "name": "normalize_text",
                "parameters": {
                    "collapse_blank_lines": True,
                },
            },
            "priority": 7,
            "max_attempts": 2,
        },
    )

    assert batch_response.status_code == 201, batch_response.text
    payload = batch_response.json()
    assert payload["status"] == "completed"
    assert payload["limit"] == 2
    assert payload["requested_count"] == 2
    assert payload["created_count"] == 1
    assert payload["skipped_count"] == 1
    assert payload["error_count"] == 0
    assert payload["created"][0]["asset_id"] == sources[0]["asset_id"]
    assert payload["created"][0]["priority"] == 7
    assert payload["created"][0]["max_attempts"] == 2
    assert payload["skipped"][0]["asset_id"] == sources[1]["asset_id"]
    assert "active processing job" in payload["skipped"][0]["reason"]

    over_limit_response = client.post(
        "/api/assets/processing-jobs/batch",
        json={
            "asset_ids": [source["asset_id"] for source in sources],
            "operation": {
                "name": "normalize_text",
                "parameters": {},
            },
        },
    )
    assert over_limit_response.status_code == 400
    assert "batch_create_limit" in over_limit_response.json()["detail"]


def test_local_processing_executor_uses_configured_concurrency_slots(monkeypatch):
    from src.assets.local_processing import LocalProcessingExecutorService

    config = SimpleNamespace(
        get=lambda key, default=None: {
            "assets.local_processing.enabled": True,
            "assets.local_processing.worker_id": "local-worker",
            "assets.local_processing.default_batch_limit": 4,
            "assets.local_processing.max_batch_limit": 4,
            "assets.local_processing.max_batch_run_seconds": 30.0,
            "assets.local_processing.default_concurrency": 3,
            "assets.local_processing.max_concurrency": 3,
            "assets.local_processing.concurrent_worker_id_template": (
                "{worker_id}-slot-{slot}"
            ),
            "assets.processing_jobs.completed_status": "completed",
            "assets.processing_jobs.failed_status": "failed",
        }.get(key, default)
    )
    service = LocalProcessingExecutorService(config, object())
    active_lock = threading.Lock()
    active_count = 0
    max_active_count = 0
    worker_ids = []

    monkeypatch.setattr(service, "_target_operator_names", lambda _name: ["normalize_text"])
    monkeypatch.setattr(service, "_register_worker", lambda **_kwargs: None)

    def fake_execute_next_registered_job(*, worker_id, lease_seconds, operator_names):
        nonlocal active_count, max_active_count
        with active_lock:
            active_count += 1
            max_active_count = max(max_active_count, active_count)
            worker_ids.append(worker_id)
        time.sleep(0.08)
        with active_lock:
            active_count -= 1
        return {
            "status": "completed",
            "job": {
                "job_id": f"job-{len(worker_ids)}",
                "status": "completed",
                "worker_id": worker_id,
            },
            "output_asset": None,
            "output_assets": [],
            "message": "completed",
        }

    monkeypatch.setattr(
        service,
        "_execute_next_registered_job",
        fake_execute_next_registered_job,
    )

    result = service.execute_queued({})

    assert result["status"] == "completed"
    assert result["processed_count"] == 4
    assert result["concurrency"] == 3
    assert max_active_count == 3
    assert set(worker_ids[:3]) == {
        "local-worker-slot-1",
        "local-worker-slot-2",
        "local-worker-slot-3",
    }


def _enable_table_local_processing(db, output_dir: Path) -> None:
    db.config.values.update({
        "assets.local_processing.enabled": True,
        "assets.local_processing.worker_id": "local-table-worker",
        "assets.local_processing.display_name": "Local Table Worker",
        "assets.local_processing.output_dir": str(output_dir),
        "assets.local_processing.default_batch_limit": 2,
        "assets.local_processing.max_batch_limit": 5,
        "assets.local_processing.max_batch_run_seconds": 300.0,
        "assets.local_processing.operator_bindings": {
            "normalize_table": {
                "kind": "table_normalize",
                "output_modality": "table",
                "output_mime_type": "text/csv",
                "output_extension": ".csv",
                "output_name_suffix": "normalized",
                "output_filename_template": "{source_stem}.{suffix}.{job_id}{extension}",
                "encoding": "utf-8",
                "read_errors": "strict",
                "input_delimiter": ",",
                "output_delimiter": ",",
                "quotechar": "\"",
                "output_lineterminator": "\n",
                "trim_headers": True,
                "trim_cells": True,
                "drop_empty_rows": True,
                "ensure_trailing_newline": True,
                "max_input_bytes": 1024,
                "metadata_key": "local_processing",
            }
        },
    })


def _enable_document_local_processing(db, output_dir: Path) -> None:
    db.config.values.update({
        "assets.local_processing.enabled": True,
        "assets.local_processing.worker_id": "local-document-worker",
        "assets.local_processing.display_name": "Local Document Worker",
        "assets.local_processing.output_dir": str(output_dir),
        "assets.local_processing.default_batch_limit": 2,
        "assets.local_processing.max_batch_limit": 5,
        "assets.local_processing.max_batch_run_seconds": 300.0,
        "assets.local_processing.operator_bindings": {
            "extract_document_text": {
                "kind": "document_text_extract",
                "output_modality": "text",
                "output_mime_type": "text/plain",
                "output_extension": ".txt",
                "output_name_suffix": "extracted",
                "output_filename_template": "{source_stem}.{suffix}.{job_id}{extension}",
                "encoding": "utf-8",
                "read_errors": "strict",
                "html_extensions": [".html", ".htm"],
                "plain_text_extensions": [".md", ".txt"],
                "docx_extensions": [".docx"],
                "docx_document_xml_path": "word/document.xml",
                "pdf_extensions": [".pdf"],
                "pdf_backend": "pypdf",
                "pdf_page_separator": "\n",
                "pdf_max_pages": 10,
                "ignored_html_tags": ["script", "style", "head", "title"],
                "html_block_tags": ["body", "h1", "p"],
                "strip_html_tags": True,
                "trim_lines": True,
                "collapse_blank_lines": True,
                "ensure_trailing_newline": True,
                "max_input_bytes": 4096,
                "metadata_key": "local_processing",
            }
        },
    })
    db.config.values["assets.processing_operator_registry.operators"].append({
        "name": "extract_document_text",
        "version": "1.0",
        "label": "Extract document text",
        "category": "extraction",
        "input_modalities": ["document"],
        "output_modalities": ["text"],
        "enabled": True,
        "parameter_schema": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
    })


def _enable_audio_local_processing(db, output_dir: Path) -> None:
    db.config.values.update({
        "assets.local_processing.enabled": True,
        "assets.local_processing.worker_id": "local-audio-worker",
        "assets.local_processing.display_name": "Local Audio Worker",
        "assets.local_processing.output_dir": str(output_dir),
        "assets.local_processing.default_batch_limit": 2,
        "assets.local_processing.max_batch_limit": 5,
        "assets.local_processing.max_batch_run_seconds": 300.0,
        "assets.local_processing.operator_bindings": {
            "normalize_wav": {
                "kind": "wav_normalize",
                "output_modality": "audio",
                "output_mime_type": "audio/wav",
                "output_extension": ".wav",
                "output_name_suffix": "normalized",
                "output_filename_template": "{source_stem}.{suffix}.{job_id}{extension}",
                "max_input_bytes": 1048576,
                "max_duration_seconds": 30.0,
                "allowed_input_sample_width_bytes": [1, 2, 3, 4],
                "max_input_channels": 8,
                "output_sample_width_bytes": 2,
                "silence_threshold_dbfs": -50.0,
                "clipping_threshold_ratio": 0.999,
                "metadata_key": "local_processing",
                "temp_extension": ".partial",
            }
        },
    })
    db.config.values["assets.processing_operator_registry.operators"].append({
        "name": "normalize_wav",
        "version": "1.0",
        "label": "Normalize WAV audio",
        "description": "Convert PCM WAV audio into a consistent training-data format.",
        "category": "normalization",
        "input_modalities": ["audio"],
        "output_modalities": ["audio"],
        "enabled": True,
        "parameter_schema": {
            "type": "object",
            "properties": {
                "target_sample_rate": {
                    "type": "integer",
                    "enum": [8000, 16000, 22050, 32000, 44100, 48000],
                    "default": 16000,
                },
                "target_channels": {
                    "type": "integer",
                    "enum": [1, 2],
                    "default": 1,
                },
                "target_sample_width_bits": {
                    "type": "integer",
                    "enum": [16],
                    "default": 16,
                },
            },
            "additionalProperties": False,
        },
    })


def _enable_pointcloud_local_processing(db, output_dir: Path) -> None:
    db.config.values.update({
        "assets.local_processing.enabled": True,
        "assets.local_processing.worker_id": "local-pointcloud-worker",
        "assets.local_processing.display_name": "Local Pointcloud Worker",
        "assets.local_processing.output_dir": str(output_dir),
        "assets.local_processing.default_batch_limit": 2,
        "assets.local_processing.max_batch_limit": 5,
        "assets.local_processing.max_batch_run_seconds": 300.0,
        "assets.local_processing.operator_bindings": {
            "normalize_pointcloud": {
                "kind": "pointcloud_normalize",
                "output_modality": "pointcloud",
                "output_mime_type": "application/octet-stream",
                "output_extension": ".bin",
                "output_name_suffix": "normalized",
                "output_filename_template": "{source_stem}.{suffix}.{job_id}{extension}",
                "input_bin_dimension": 4,
                "output_bin_dimension": 4,
                "bin_source_format": "bin_float32_xyzi",
                "pcd_ascii_source_format": "pcd_ascii",
                "output_format": "bin_float32_xyzi",
                "pcd_encoding": "utf-8",
                "pcd_required_fields": ["x", "y", "z", "intensity"],
                "pcd_supported_data_modes": ["ascii"],
                "max_input_bytes": 1048576,
                "allowed_input_extensions": [".bin", ".pcd"],
                "metadata_key": "local_processing",
                "temp_extension": ".partial",
            }
        },
    })
    db.config.values["assets.processing_operator_registry.operators"].append({
        "name": "normalize_pointcloud",
        "version": "1.0",
        "label": "Normalize pointcloud",
        "description": "Filter and downsample pointcloud files into a consistent training-data handoff format.",
        "category": "normalization",
        "input_modalities": ["pointcloud"],
        "output_modalities": ["pointcloud"],
        "enabled": True,
        "parameter_schema": {
            "type": "object",
            "properties": {
                "voxel_size": {
                    "type": "number",
                    "minimum": 0.01,
                    "maximum": 5.0,
                    "default": 0.5,
                },
                "x_min": {"type": "number", "default": -5.0},
                "x_max": {"type": "number", "default": 5.0},
                "y_min": {"type": "number", "default": -5.0},
                "y_max": {"type": "number", "default": 5.0},
                "z_min": {"type": "number", "default": -2.0},
                "z_max": {"type": "number", "default": 2.0},
            },
            "additionalProperties": False,
        },
    })


def _enable_video_local_processing(db, output_dir: Path) -> None:
    db.config.values.update({
        "assets.local_processing.enabled": True,
        "assets.local_processing.worker_id": "local-video-worker",
        "assets.local_processing.display_name": "Local Video Worker",
        "assets.local_processing.output_dir": str(output_dir),
        "assets.local_processing.default_batch_limit": 2,
        "assets.local_processing.max_batch_limit": 5,
        "assets.local_processing.max_batch_run_seconds": 300.0,
        "assets.local_processing.operator_bindings": {
            "normalize_video": {
                "kind": "video_normalize",
                "output_modality": "video",
                "output_mime_type": "video/mp4",
                "output_extension": ".mp4",
                "output_name_suffix": "normalized",
                "output_filename_template": "{source_stem}.{suffix}.{job_id}{extension}",
                "max_input_bytes": 1048576,
                "max_duration_seconds": 30.0,
                "max_input_frames": 300,
                "max_width": 1920,
                "max_height": 1080,
                "minimum_fps": 0.01,
                "allowed_input_extensions": [".avi", ".mp4"],
                "output_codec": "avc1",
                "source_format": "opencv_video",
                "output_format": "mp4_h264",
                "metadata_key": "local_processing",
                "temp_name_suffix": ".partial.mp4",
            }
        },
    })
    db.config.values["assets.processing_operator_registry.operators"].append({
        "name": "normalize_video",
        "version": "1.0",
        "label": "Normalize video",
        "description": "Transcode video into a consistent MP4 training-data handoff format.",
        "category": "normalization",
        "input_modalities": ["video"],
        "output_modalities": ["video"],
        "enabled": True,
        "parameter_schema": {
            "type": "object",
            "properties": {
                "frame_step": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 60,
                    "default": 1,
                },
            },
            "additionalProperties": False,
        },
    })


def _enable_video_keyframe_local_processing(db, output_dir: Path) -> None:
    db.config.values.update({
        "assets.local_processing.enabled": True,
        "assets.local_processing.worker_id": "local-video-keyframe-worker",
        "assets.local_processing.display_name": "Local Video Keyframe Worker",
        "assets.local_processing.output_dir": str(output_dir),
        "assets.local_processing.default_batch_limit": 2,
        "assets.local_processing.max_batch_limit": 5,
        "assets.local_processing.max_batch_run_seconds": 300.0,
        "assets.local_processing.operator_bindings": {
            "extract_video_keyframes": {
                "kind": "video_keyframe_extract",
                "output_modality": "image",
                "output_mime_type": "image/jpeg",
                "output_extension": ".jpg",
                "output_name_suffix": "keyframe",
                "output_filename_template": (
                    "{source_stem}.{suffix}.{job_id}.{frame_index}{extension}"
                ),
                "max_input_bytes": 1048576,
                "max_duration_seconds": 30.0,
                "max_input_frames": 300,
                "max_output_frames": 20,
                "max_width": 1920,
                "max_height": 1080,
                "minimum_fps": 0.01,
                "allowed_input_extensions": [".avi", ".mp4"],
                "source_format": "opencv_video",
                "output_format": "jpeg",
                "jpeg_quality": 95,
                "frame_index_width": 6,
                "metadata_key": "local_processing",
                "temp_name_suffix": ".partial",
            }
        },
    })
    db.config.values["assets.processing_operator_registry.operators"].append({
        "name": "extract_video_keyframes",
        "version": "1.0",
        "label": "Extract video keyframes",
        "description": "Extract video frames into image assets ready for annotation.",
        "category": "extraction",
        "input_modalities": ["video"],
        "output_modalities": ["image"],
        "enabled": True,
        "parameter_schema": {
            "type": "object",
            "properties": {
                "frame_step": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 60,
                    "default": 30,
                },
            },
            "additionalProperties": False,
        },
    })


def _write_pcm_wav(
    path: Path,
    *,
    sample_rate: int = 8000,
    channels: int = 2,
    duration_seconds: float = 0.1,
    frequency_hz: float = 440.0,
) -> None:
    frame_count = int(sample_rate * duration_seconds)
    frames = bytearray()
    for index in range(frame_count):
        sample = int(
            12000
            * math.sin(2.0 * math.pi * frequency_hz * index / sample_rate)
        )
        for channel_index in range(channels):
            channel_sample = sample if channel_index == 0 else sample // 2
            frames.extend(struct.pack("<h", channel_sample))
    with wave.open(str(path), "wb") as writer:
        writer.setnchannels(channels)
        writer.setsampwidth(2)
        writer.setframerate(sample_rate)
        writer.writeframes(bytes(frames))


def _write_bin_pointcloud(path: Path, points: list[tuple[float, float, float, float]]) -> None:
    path.write_bytes(
        b"".join(struct.pack("<ffff", *point) for point in points)
    )


def _write_ascii_pcd(path: Path, points: list[tuple[float, float, float, float]]) -> None:
    header = (
        "# .PCD v0.7 - Point Cloud Data file format\n"
        "VERSION 0.7\n"
        "FIELDS x y z intensity\n"
        "SIZE 4 4 4 4\n"
        "TYPE F F F F\n"
        "COUNT 1 1 1 1\n"
        f"WIDTH {len(points)}\n"
        "HEIGHT 1\n"
        "VIEWPOINT 0 0 0 1 0 0 0\n"
        f"POINTS {len(points)}\n"
        "DATA ascii\n"
    )
    rows = "\n".join(
        f"{x} {y} {z} {intensity}" for x, y, z, intensity in points
    )
    path.write_text(f"{header}{rows}\n", encoding="utf-8")


def _write_test_video(
    path: Path,
    *,
    frame_count: int = 8,
    fps: float = 8.0,
    width: int = 64,
    height: int = 48,
) -> None:
    writer = cv2.VideoWriter(
        str(path),
        cv2.VideoWriter_fourcc(*"MJPG"),
        fps,
        (width, height),
    )
    assert writer.isOpened()
    try:
        for index in range(frame_count):
            frame = np.full(
                (height, width, 3),
                (index * 20, 50, 200 - index * 10),
                dtype=np.uint8,
            )
            writer.write(frame)
    finally:
        writer.release()


def _write_minimal_docx(path: Path, paragraphs: list[str]) -> None:
    paragraph_xml = "".join(
        (
            "<w:p><w:r><w:t>"
            f"{paragraph}"
            "</w:t></w:r></w:p>"
        )
        for paragraph in paragraphs
    )
    document_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body>{paragraph_xml}</w:body>"
        "</w:document>"
    )
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(
            "[Content_Types].xml",
            (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                '<Default Extension="xml" ContentType="application/xml"/>'
                '<Override PartName="/word/document.xml" '
                'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
                "</Types>"
            ),
        )
        archive.writestr("word/document.xml", document_xml)


def _write_minimal_pdf(path: Path, lines: list[str]) -> None:
    def _escape_pdf_text(value: str) -> str:
        return value.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    text_commands = ["BT", "/F1 12 Tf", "72 720 Td", "16 TL"]
    for index, line in enumerate(lines):
        if index:
            text_commands.append("T*")
        text_commands.append(f"({_escape_pdf_text(line)}) Tj")
    text_commands.append("ET")
    content_stream = "\n".join(text_commands).encode("latin-1")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>"
        ),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
        (
            f"<< /Length {len(content_stream)} >>\nstream\n".encode("ascii")
            + content_stream
            + b"\nendstream"
        ),
    ]
    document = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0]
    for object_number, body in enumerate(objects, start=1):
        offsets.append(len(document))
        document.extend(f"{object_number} 0 obj\n".encode("ascii"))
        document.extend(body)
        document.extend(b"\nendobj\n")
    xref_offset = len(document)
    document.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    document.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        document.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    document.extend(
        (
            f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
            f"startxref\n{xref_offset}\n%%EOF\n"
        ).encode("ascii")
    )
    path.write_bytes(document)


def test_local_processing_executor_completes_text_job_and_registers_derivation(
    asset_client,
    tmp_path,
):
    client, db = asset_client
    output_dir = tmp_path / "local_processing_outputs"
    db.config.values.update({
        "assets.local_processing.enabled": True,
        "assets.local_processing.worker_id": "local-text-worker",
        "assets.local_processing.display_name": "Local Text Worker",
        "assets.local_processing.output_dir": str(output_dir),
        "assets.local_processing.default_batch_limit": 2,
        "assets.local_processing.max_batch_limit": 5,
        "assets.local_processing.max_batch_run_seconds": 300.0,
        "assets.local_processing.operator_bindings": {
            "normalize_text": {
                "kind": "text_normalize",
                "output_modality": "text",
                "output_mime_type": "text/plain",
                "output_extension": ".txt",
                "output_name_suffix": "normalized",
                "output_filename_template": "{source_stem}.{suffix}.{job_id}{extension}",
                "encoding": "utf-8",
                "read_errors": "strict",
                "ensure_trailing_newline": True,
                "max_input_bytes": 1024,
                "metadata_key": "local_processing",
            }
        },
    })
    db.config.values["assets.processing_operator_registry.operators"].append({
        "name": "normalize_text",
        "version": "1.0",
        "label": "Normalize text",
        "category": "normalization",
        "input_modalities": ["text"],
        "output_modalities": ["text"],
        "enabled": True,
        "parameter_schema": {
            "type": "object",
            "properties": {
                "trim_trailing_whitespace": {"type": "boolean", "default": True},
                "collapse_blank_lines": {"type": "boolean", "default": True},
            },
            "additionalProperties": False,
        },
    })

    source_path = tmp_path / "messy.txt"
    source_path.write_text(" Hello  \r\n\r\n\r\nWorld   \r\n", encoding="utf-8")
    source_response = client.post(
        "/api/assets",
        json={
            "name": "messy.txt",
            "uri": str(source_path),
            "modality": "text",
            "mime_type": "text/plain",
            "source_type": "upload",
            "status": "ready",
            "metadata": {},
        },
    )
    assert source_response.status_code == 201, source_response.text
    source = source_response.json()
    job_response = client.post(
        f"/api/assets/{source['asset_id']}/processing-jobs",
        json={
            "operation": {
                "name": "normalize_text",
                "parameters": {},
            }
        },
    )
    assert job_response.status_code == 201, job_response.text
    queued_job = job_response.json()

    execute_response = client.post("/api/assets/processing-jobs/execute-next", json={})

    assert execute_response.status_code == 200, execute_response.text
    payload = execute_response.json()
    assert payload["status"] == "completed"
    assert payload["job"]["job_id"] == queued_job["job_id"]
    assert payload["job"]["status"] == "completed"
    assert payload["job"]["worker_id"] == "local-text-worker"
    output_asset = payload["output_asset"]
    assert output_asset["asset_id"] == payload["job"]["output_asset_id"]
    assert output_asset["parent_asset_id"] == source["asset_id"]
    assert output_asset["modality"] == "text"
    assert output_asset["source_type"] == "processor"
    assert output_asset["metadata"]["local_processing"]["executor"] == "text_normalize"
    assert Path(output_asset["uri"]).read_text(encoding="utf-8") == " Hello\nWorld\n"
    assert Path(output_asset["uri"]).is_relative_to(output_dir)

    refreshed_source = client.get(f"/api/assets/{source['asset_id']}").json()
    assert refreshed_source["status"] == "ready"
    events = client.get(
        f"/api/assets/processing-jobs/{queued_job['job_id']}/events"
    ).json()["items"]
    assert [item["event_type"] for item in events] == [
        "queued",
        "claimed",
        "completed",
    ]


def test_local_processing_executor_batches_queued_text_jobs_up_to_configured_limit(
    asset_client,
    tmp_path,
):
    client, db = asset_client
    output_dir = tmp_path / "local_processing_outputs"
    _enable_text_local_processing(db, output_dir)
    queued_jobs = []
    for index in range(3):
        _source, job = _create_text_processing_job(
            client,
            tmp_path / f"messy-{index}.txt",
        )
        queued_jobs.append(job)

    execute_response = client.post(
        "/api/assets/processing-jobs/execute-queued",
        json={"limit": 2},
    )

    assert execute_response.status_code == 200, execute_response.text
    payload = execute_response.json()
    assert payload["status"] == "completed"
    assert payload["limit"] == 2
    assert payload["processed_count"] == 2
    assert payload["completed_count"] == 2
    assert payload["failed_count"] == 0
    assert len(payload["items"]) == 2
    assert {item["job"]["job_id"] for item in payload["items"]}.issubset(
        {job["job_id"] for job in queued_jobs}
    )
    assert all(item["output_asset"] for item in payload["items"])
    assert len(list(output_dir.glob("*.txt"))) == 2

    jobs_response = client.get("/api/assets/processing-jobs")
    assert jobs_response.status_code == 200, jobs_response.text
    jobs_by_id = {item["job_id"]: item for item in jobs_response.json()["items"]}
    statuses = [jobs_by_id[job["job_id"]]["status"] for job in queued_jobs]
    assert statuses.count("completed") == 2
    assert statuses.count("queued") == 1

    over_limit_response = client.post(
        "/api/assets/processing-jobs/execute-queued",
        json={"limit": 6},
    )
    assert over_limit_response.status_code == 400
    assert "max_batch_limit" in over_limit_response.json()["detail"]


def test_local_processing_executor_stops_batch_at_configured_time_budget(
    asset_client,
    tmp_path,
    monkeypatch,
):
    client, db = asset_client
    output_dir = tmp_path / "local_processing_outputs"
    _enable_text_local_processing(db, output_dir)
    db.config.values["assets.local_processing.max_batch_run_seconds"] = 1
    queued_jobs = []
    for index in range(3):
        _source, job = _create_text_processing_job(
            client,
            tmp_path / f"budgeted-{index}.txt",
        )
        queued_jobs.append(job)

    import src.assets.local_processing as local_processing_module

    ticks = iter([0.0, 1.5, 1.5])
    monkeypatch.setattr(
        local_processing_module,
        "time",
        SimpleNamespace(monotonic=lambda: next(ticks)),
        raising=False,
    )

    execute_response = client.post(
        "/api/assets/processing-jobs/execute-queued",
        json={"limit": 3},
    )

    assert execute_response.status_code == 200, execute_response.text
    payload = execute_response.json()
    assert payload["status"] == "completed"
    assert payload["processed_count"] == 1
    assert payload["completed_count"] == 1
    assert payload["failed_count"] == 0
    assert payload["stop_reason"] == "time_budget_exhausted"
    assert payload["time_budget_seconds"] == 1
    assert payload["elapsed_seconds"] == 1.5

    jobs_response = client.get("/api/assets/processing-jobs")
    assert jobs_response.status_code == 200, jobs_response.text
    jobs_by_id = {item["job_id"]: item for item in jobs_response.json()["items"]}
    statuses = [jobs_by_id[job["job_id"]]["status"] for job in queued_jobs]
    assert statuses.count("completed") == 1
    assert statuses.count("queued") == 2


def test_local_processing_executor_normalizes_csv_table_asset(
    asset_client,
    tmp_path,
):
    client, db = asset_client
    output_dir = tmp_path / "local_processing_outputs"
    _enable_table_local_processing(db, output_dir)
    source_path = tmp_path / "messy-table.csv"
    source_path.write_text(
        " name , age , city \r\n Alice , 30 , Beijing \r\n , , \r\n Bob , 25 , Shanghai \r\n",
        encoding="utf-8",
    )
    source_response = client.post(
        "/api/assets",
        json={
            "name": "messy-table.csv",
            "uri": str(source_path),
            "modality": "table",
            "mime_type": "text/csv",
            "source_type": "upload",
            "status": "ready",
            "metadata": {},
        },
    )
    assert source_response.status_code == 201, source_response.text
    source = source_response.json()
    job_response = client.post(
        f"/api/assets/{source['asset_id']}/processing-jobs",
        json={
            "operation": {
                "name": "normalize_table",
                "parameters": {},
            }
        },
    )
    assert job_response.status_code == 201, job_response.text
    queued_job = job_response.json()

    execute_response = client.post(
        "/api/assets/processing-jobs/execute-next",
        json={"operator_name": "normalize_table"},
    )

    assert execute_response.status_code == 200, execute_response.text
    payload = execute_response.json()
    assert payload["status"] == "completed"
    assert payload["job"]["job_id"] == queued_job["job_id"]
    assert payload["job"]["worker_id"] == "local-table-worker"
    assert payload["job"]["metrics"]["row_count"] == 2
    assert payload["job"]["metrics"]["column_count"] == 3
    assert payload["job"]["metrics"]["dropped_empty_row_count"] == 1
    output_asset = payload["output_asset"]
    assert output_asset["parent_asset_id"] == source["asset_id"]
    assert output_asset["modality"] == "table"
    assert output_asset["mime_type"] == "text/csv"
    assert output_asset["metadata"]["local_processing"]["executor"] == "table_normalize"
    assert Path(output_asset["uri"]).read_text(encoding="utf-8") == (
        "name,age,city\nAlice,30,Beijing\nBob,25,Shanghai\n"
    )
    assert Path(output_asset["uri"]).is_relative_to(output_dir)


def test_local_processing_executor_extracts_text_from_html_document_asset(
    asset_client,
    tmp_path,
):
    client, db = asset_client
    output_dir = tmp_path / "local_processing_outputs"
    _enable_document_local_processing(db, output_dir)
    source_path = tmp_path / "source-document.html"
    source_path.write_text(
        (
            "<html><head><title>Ignore title</title>"
            "<style>.hidden{display:none}</style>"
            "<script>window.bad = true;</script></head>"
            "<body><h1> Training Notes </h1>"
            "<p> First paragraph. </p>"
            "<p>Second&nbsp;paragraph.</p></body></html>"
        ),
        encoding="utf-8",
    )
    source_response = client.post(
        "/api/assets",
        json={
            "name": "source-document.html",
            "uri": str(source_path),
            "modality": "document",
            "mime_type": "text/html",
            "source_type": "upload",
            "status": "ready",
            "metadata": {},
        },
    )
    assert source_response.status_code == 201, source_response.text
    source = source_response.json()
    job_response = client.post(
        f"/api/assets/{source['asset_id']}/processing-jobs",
        json={
            "operation": {
                "name": "extract_document_text",
                "parameters": {},
            }
        },
    )
    assert job_response.status_code == 201, job_response.text
    queued_job = job_response.json()

    execute_response = client.post(
        "/api/assets/processing-jobs/execute-next",
        json={"operator_name": "extract_document_text"},
    )

    assert execute_response.status_code == 200, execute_response.text
    payload = execute_response.json()
    assert payload["status"] == "completed"
    assert payload["job"]["job_id"] == queued_job["job_id"]
    assert payload["job"]["worker_id"] == "local-document-worker"
    assert payload["job"]["metrics"]["line_count"] == 3
    assert payload["job"]["metrics"]["character_count"] == 50
    output_asset = payload["output_asset"]
    assert output_asset["parent_asset_id"] == source["asset_id"]
    assert output_asset["modality"] == "text"
    assert output_asset["mime_type"] == "text/plain"
    assert output_asset["metadata"]["local_processing"]["executor"] == "document_text_extract"
    assert output_asset["metadata"]["local_processing"]["source_extension"] == ".html"
    assert Path(output_asset["uri"]).read_text(encoding="utf-8") == (
        "Training Notes\nFirst paragraph.\nSecond paragraph.\n"
    )
    assert Path(output_asset["uri"]).is_relative_to(output_dir)


def test_local_processing_executor_extracts_text_from_docx_document_asset(
    asset_client,
    tmp_path,
):
    client, db = asset_client
    output_dir = tmp_path / "local_processing_outputs"
    _enable_document_local_processing(db, output_dir)
    source_path = tmp_path / "source-document.docx"
    _write_minimal_docx(
        source_path,
        [
            "Executive Summary",
            "Collect customer feedback.",
            "Training ready.",
        ],
    )
    source_response = client.post(
        "/api/assets",
        json={
            "name": "source-document.docx",
            "uri": str(source_path),
            "modality": "document",
            "mime_type": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            "source_type": "upload",
            "status": "ready",
            "metadata": {},
        },
    )
    assert source_response.status_code == 201, source_response.text
    source = source_response.json()
    job_response = client.post(
        f"/api/assets/{source['asset_id']}/processing-jobs",
        json={
            "operation": {
                "name": "extract_document_text",
                "parameters": {},
            }
        },
    )
    assert job_response.status_code == 201, job_response.text
    queued_job = job_response.json()

    execute_response = client.post(
        "/api/assets/processing-jobs/execute-next",
        json={"operator_name": "extract_document_text"},
    )

    assert execute_response.status_code == 200, execute_response.text
    payload = execute_response.json()
    assert payload["status"] == "completed"
    assert payload["job"]["job_id"] == queued_job["job_id"]
    assert payload["job"]["worker_id"] == "local-document-worker"
    assert payload["job"]["metrics"]["line_count"] == 3
    assert payload["job"]["metrics"]["character_count"] == 61
    output_asset = payload["output_asset"]
    assert output_asset["parent_asset_id"] == source["asset_id"]
    assert output_asset["modality"] == "text"
    assert output_asset["metadata"]["local_processing"]["source_extension"] == ".docx"
    assert output_asset["metadata"]["local_processing"]["source_format"] == "docx"
    assert Path(output_asset["uri"]).read_text(encoding="utf-8") == (
        "Executive Summary\n"
        "Collect customer feedback.\n"
        "Training ready.\n"
    )
    assert Path(output_asset["uri"]).is_relative_to(output_dir)


def test_local_processing_executor_extracts_text_from_pdf_document_asset(
    asset_client,
    tmp_path,
):
    client, db = asset_client
    output_dir = tmp_path / "local_processing_outputs"
    _enable_document_local_processing(db, output_dir)
    source_path = tmp_path / "source-document.pdf"
    _write_minimal_pdf(
        source_path,
        [
            "Training PDF",
            "Collect and label data.",
        ],
    )
    source_response = client.post(
        "/api/assets",
        json={
            "name": "source-document.pdf",
            "uri": str(source_path),
            "modality": "document",
            "mime_type": "application/pdf",
            "source_type": "upload",
            "status": "ready",
            "metadata": {},
        },
    )
    assert source_response.status_code == 201, source_response.text
    source = source_response.json()
    job_response = client.post(
        f"/api/assets/{source['asset_id']}/processing-jobs",
        json={
            "operation": {
                "name": "extract_document_text",
                "parameters": {},
            }
        },
    )
    assert job_response.status_code == 201, job_response.text
    queued_job = job_response.json()

    execute_response = client.post(
        "/api/assets/processing-jobs/execute-next",
        json={"operator_name": "extract_document_text"},
    )

    assert execute_response.status_code == 200, execute_response.text
    payload = execute_response.json()
    assert payload["status"] == "completed"
    assert payload["job"]["job_id"] == queued_job["job_id"]
    assert payload["job"]["worker_id"] == "local-document-worker"
    assert payload["job"]["metrics"]["page_count"] == 1
    assert payload["job"]["metrics"]["line_count"] == 2
    output_asset = payload["output_asset"]
    assert output_asset["parent_asset_id"] == source["asset_id"]
    assert output_asset["modality"] == "text"
    assert output_asset["metadata"]["local_processing"]["source_extension"] == ".pdf"
    assert output_asset["metadata"]["local_processing"]["source_format"] == "pdf"
    assert Path(output_asset["uri"]).read_text(encoding="utf-8") == (
        "Training PDF\nCollect and label data.\n"
    )
    assert Path(output_asset["uri"]).is_relative_to(output_dir)


def test_local_processing_executor_normalizes_pcm_wav_and_records_quality_metrics(
    asset_client,
    tmp_path,
):
    client, db = asset_client
    output_dir = tmp_path / "local_processing_outputs"
    _enable_audio_local_processing(db, output_dir)
    source_path = tmp_path / "stereo-8khz.wav"
    _write_pcm_wav(source_path)
    source_response = client.post(
        "/api/assets",
        json={
            "name": source_path.name,
            "uri": str(source_path),
            "modality": "audio",
            "mime_type": "audio/wav",
            "source_type": "upload",
            "status": "ready",
            "metadata": {},
        },
    )
    assert source_response.status_code == 201, source_response.text
    source = source_response.json()

    job_response = client.post(
        f"/api/assets/{source['asset_id']}/processing-jobs",
        json={
            "operation": {
                "name": "normalize_wav",
                "parameters": {},
            }
        },
    )
    assert job_response.status_code == 201, job_response.text
    queued_job = job_response.json()
    assert queued_job["parameters"] == {
        "target_sample_rate": 16000,
        "target_channels": 1,
        "target_sample_width_bits": 16,
    }

    execute_response = client.post(
        "/api/assets/processing-jobs/execute-next",
        json={"operator_name": "normalize_wav"},
    )

    assert execute_response.status_code == 200, execute_response.text
    payload = execute_response.json()
    assert payload["status"] == "completed"
    assert payload["job"]["job_id"] == queued_job["job_id"]
    assert payload["job"]["worker_id"] == "local-audio-worker"
    output_asset = payload["output_asset"]
    assert output_asset["parent_asset_id"] == source["asset_id"]
    assert output_asset["modality"] == "audio"
    assert output_asset["mime_type"] == "audio/wav"
    assert output_asset["metadata"]["local_processing"]["executor"] == "wav_normalize"
    assert output_asset["metadata"]["local_processing"]["source_format"] == "pcm_wav"
    output_path = Path(output_asset["uri"])
    assert output_path.is_relative_to(output_dir)
    with wave.open(str(output_path), "rb") as reader:
        assert reader.getnchannels() == 1
        assert reader.getframerate() == 16000
        assert reader.getsampwidth() == 2
        assert reader.getcomptype() == "NONE"
        assert reader.getnframes() == 1600

    metrics = payload["job"]["metrics"]
    assert metrics["input_sample_rate"] == 8000
    assert metrics["output_sample_rate"] == 16000
    assert metrics["input_channels"] == 2
    assert metrics["output_channels"] == 1
    assert metrics["output_sample_width_bits"] == 16
    assert metrics["duration_seconds"] == pytest.approx(0.1, abs=0.001)
    assert 0.0 < metrics["peak_amplitude_ratio"] < 1.0
    assert 0.0 < metrics["rms_amplitude_ratio"] < 1.0
    assert 0.0 <= metrics["silent_frame_ratio"] <= 1.0
    assert metrics["clipped_frame_ratio"] == 0.0

    lineage = client.get(
        f"/api/assets/{output_asset['asset_id']}/lineage"
    ).json()
    processing = lineage["asset"]["metadata"]["processing"]
    assert processing["name"] == "normalize_wav"
    assert processing["version"] == "1.0"
    assert processing["parameters"]["target_sample_rate"] == 16000
    assert processing["metrics"]["output_channels"] == 1
    events = client.get(
        f"/api/assets/processing-jobs/{queued_job['job_id']}/events"
    ).json()["items"]
    assert [item["event_type"] for item in events] == [
        "queued",
        "claimed",
        "completed",
    ]


def test_local_processing_executor_rejects_corrupt_wav_without_partial_output(
    asset_client,
    tmp_path,
):
    client, db = asset_client
    output_dir = tmp_path / "local_processing_outputs"
    _enable_audio_local_processing(db, output_dir)
    source_path = tmp_path / "corrupt.wav"
    source_path.write_bytes(b"not-a-wave-file")
    source = client.post(
        "/api/assets",
        json={
            "name": source_path.name,
            "uri": str(source_path),
            "modality": "audio",
            "mime_type": "audio/wav",
            "source_type": "upload",
            "status": "ready",
            "metadata": {},
        },
    ).json()
    queued_job = client.post(
        f"/api/assets/{source['asset_id']}/processing-jobs",
        json={
            "operation": {
                "name": "normalize_wav",
                "parameters": {},
            }
        },
    ).json()

    execute_response = client.post(
        "/api/assets/processing-jobs/execute-next",
        json={"operator_name": "normalize_wav"},
    )

    assert execute_response.status_code == 200, execute_response.text
    payload = execute_response.json()
    assert payload["status"] == "failed"
    assert payload["output_asset"] is None
    assert payload["job"]["job_id"] == queued_job["job_id"]
    assert payload["job"]["error_details"]["exception_type"] == "AssetValidationError"
    assert "valid PCM WAV" in payload["message"]
    assert not list(output_dir.glob("*.wav"))
    assert not list(output_dir.glob("*.partial"))
    assert client.get(f"/api/assets/{source['asset_id']}").json()["status"] == "ready"
    events = client.get(
        f"/api/assets/processing-jobs/{queued_job['job_id']}/events"
    ).json()["items"]
    assert [item["event_type"] for item in events] == [
        "queued",
        "claimed",
        "failed",
    ]


def test_local_processing_executor_normalizes_bin_pointcloud_and_records_metrics(
    asset_client,
    tmp_path,
):
    client, db = asset_client
    output_dir = tmp_path / "local_processing_outputs"
    _enable_pointcloud_local_processing(db, output_dir)
    source_path = tmp_path / "scan.bin"
    _write_bin_pointcloud(
        source_path,
        [
            (0.01, 0.01, 0.0, 1.0),
            (0.02, 0.02, 0.0, 3.0),
            (1.2, 0.0, 0.0, 5.0),
            (9.0, 0.0, 0.0, 7.0),
        ],
    )
    source_response = client.post(
        "/api/assets",
        json={
            "name": source_path.name,
            "uri": str(source_path),
            "modality": "pointcloud",
            "mime_type": "application/octet-stream",
            "source_type": "upload",
            "status": "ready",
            "metadata": {},
        },
    )
    assert source_response.status_code == 201, source_response.text
    source = source_response.json()

    job_response = client.post(
        f"/api/assets/{source['asset_id']}/processing-jobs",
        json={
            "operation": {
                "name": "normalize_pointcloud",
                "parameters": {},
            }
        },
    )
    assert job_response.status_code == 201, job_response.text
    queued_job = job_response.json()
    assert queued_job["parameters"]["voxel_size"] == 0.5
    assert queued_job["parameters"]["x_max"] == 5.0

    execute_response = client.post(
        "/api/assets/processing-jobs/execute-next",
        json={"operator_name": "normalize_pointcloud"},
    )

    assert execute_response.status_code == 200, execute_response.text
    payload = execute_response.json()
    assert payload["status"] == "completed"
    assert payload["job"]["job_id"] == queued_job["job_id"]
    assert payload["job"]["worker_id"] == "local-pointcloud-worker"
    output_asset = payload["output_asset"]
    assert output_asset["parent_asset_id"] == source["asset_id"]
    assert output_asset["modality"] == "pointcloud"
    assert output_asset["mime_type"] == "application/octet-stream"
    assert output_asset["metadata"]["local_processing"]["executor"] == "pointcloud_normalize"
    assert output_asset["metadata"]["local_processing"]["source_format"] == "bin_float32_xyzi"
    assert output_asset["metadata"]["local_processing"]["output_format"] == "bin_float32_xyzi"
    output_path = Path(output_asset["uri"])
    assert output_path.is_relative_to(output_dir)
    assert output_path.suffix == ".bin"
    assert output_path.stat().st_size == 2 * 4 * 4

    metrics = payload["job"]["metrics"]
    assert metrics["input_point_count"] == 4
    assert metrics["filtered_point_count"] == 3
    assert metrics["output_point_count"] == 2
    assert metrics["dropped_point_count"] == 1
    assert metrics["point_reduction_ratio"] == pytest.approx(0.5)
    assert metrics["voxel_size"] == 0.5
    assert metrics["input_bounds"]["x"] == pytest.approx([0.01, 9.0])
    assert metrics["output_bounds"]["x"][1] == pytest.approx(1.2)

    output_values = struct.unpack("<ffffffff", output_path.read_bytes())
    assert output_values[0] == pytest.approx(0.015)
    assert output_values[1] == pytest.approx(0.015)
    assert output_values[3] == pytest.approx(2.0)

    lineage = client.get(
        f"/api/assets/{output_asset['asset_id']}/lineage"
    ).json()
    processing = lineage["asset"]["metadata"]["processing"]
    assert processing["name"] == "normalize_pointcloud"
    assert processing["version"] == "1.0"
    assert processing["parameters"]["voxel_size"] == 0.5
    assert processing["metrics"]["output_point_count"] == 2
    events = client.get(
        f"/api/assets/processing-jobs/{queued_job['job_id']}/events"
    ).json()["items"]
    assert [item["event_type"] for item in events] == [
        "queued",
        "claimed",
        "completed",
    ]


def test_local_processing_executor_normalizes_ascii_pcd_pointcloud(
    asset_client,
    tmp_path,
):
    client, db = asset_client
    output_dir = tmp_path / "local_processing_outputs"
    _enable_pointcloud_local_processing(db, output_dir)
    source_path = tmp_path / "scan.pcd"
    _write_ascii_pcd(
        source_path,
        [
            (-0.2, 0.0, 0.0, 0.5),
            (-0.1, 0.0, 0.0, 0.7),
            (2.0, 0.0, 0.0, 0.9),
        ],
    )
    source = client.post(
        "/api/assets",
        json={
            "name": source_path.name,
            "uri": str(source_path),
            "modality": "pointcloud",
            "mime_type": "application/vnd.pointcloud.pcd",
            "source_type": "upload",
            "status": "ready",
            "metadata": {},
        },
    ).json()
    queued_job = client.post(
        f"/api/assets/{source['asset_id']}/processing-jobs",
        json={
            "operation": {
                "name": "normalize_pointcloud",
                "parameters": {"voxel_size": 0.25},
            }
        },
    ).json()

    execute_response = client.post(
        "/api/assets/processing-jobs/execute-next",
        json={"operator_name": "normalize_pointcloud"},
    )

    assert execute_response.status_code == 200, execute_response.text
    payload = execute_response.json()
    assert payload["status"] == "completed"
    assert payload["job"]["job_id"] == queued_job["job_id"]
    assert payload["job"]["metrics"]["input_point_count"] == 3
    assert payload["job"]["metrics"]["output_point_count"] == 2
    output_asset = payload["output_asset"]
    assert output_asset["metadata"]["local_processing"]["source_format"] == "pcd_ascii"
    assert Path(output_asset["uri"]).is_relative_to(output_dir)
    assert Path(output_asset["uri"]).suffix == ".bin"


def test_local_processing_executor_rejects_malformed_pointcloud_without_partial_output(
    asset_client,
    tmp_path,
):
    client, db = asset_client
    output_dir = tmp_path / "local_processing_outputs"
    _enable_pointcloud_local_processing(db, output_dir)
    source_path = tmp_path / "broken.bin"
    source_path.write_bytes(b"not-a-complete-xyzi-frame")
    source = client.post(
        "/api/assets",
        json={
            "name": source_path.name,
            "uri": str(source_path),
            "modality": "pointcloud",
            "mime_type": "application/octet-stream",
            "source_type": "upload",
            "status": "ready",
            "metadata": {},
        },
    ).json()
    queued_job = client.post(
        f"/api/assets/{source['asset_id']}/processing-jobs",
        json={
            "operation": {
                "name": "normalize_pointcloud",
                "parameters": {},
            }
        },
    ).json()

    execute_response = client.post(
        "/api/assets/processing-jobs/execute-next",
        json={"operator_name": "normalize_pointcloud"},
    )

    assert execute_response.status_code == 200, execute_response.text
    payload = execute_response.json()
    assert payload["status"] == "failed"
    assert payload["output_asset"] is None
    assert payload["job"]["job_id"] == queued_job["job_id"]
    assert payload["job"]["error_details"]["exception_type"] == "AssetValidationError"
    assert "valid float32 pointcloud" in payload["message"]
    assert not list(output_dir.glob("*.bin"))
    assert not list(output_dir.glob("*.partial"))
    assert client.get(f"/api/assets/{source['asset_id']}").json()["status"] == "ready"


def test_local_processing_executor_normalizes_video_and_records_metrics(
    asset_client,
    tmp_path,
):
    client, db = asset_client
    output_dir = tmp_path / "local_processing_outputs"
    _enable_video_local_processing(db, output_dir)
    source_path = tmp_path / "source.avi"
    _write_test_video(source_path)
    source_response = client.post(
        "/api/assets",
        json={
            "name": source_path.name,
            "uri": str(source_path),
            "modality": "video",
            "mime_type": "video/x-msvideo",
            "source_type": "upload",
            "status": "ready",
            "metadata": {},
        },
    )
    assert source_response.status_code == 201, source_response.text
    source = source_response.json()

    job_response = client.post(
        f"/api/assets/{source['asset_id']}/processing-jobs",
        json={
            "operation": {
                "name": "normalize_video",
                "parameters": {"frame_step": 2},
            }
        },
    )
    assert job_response.status_code == 201, job_response.text
    queued_job = job_response.json()

    execute_response = client.post(
        "/api/assets/processing-jobs/execute-next",
        json={"operator_name": "normalize_video"},
    )

    assert execute_response.status_code == 200, execute_response.text
    payload = execute_response.json()
    assert payload["status"] == "completed", payload
    assert payload["job"]["job_id"] == queued_job["job_id"]
    assert payload["job"]["worker_id"] == "local-video-worker"
    output_asset = payload["output_asset"]
    assert output_asset["parent_asset_id"] == source["asset_id"]
    assert output_asset["modality"] == "video"
    assert output_asset["mime_type"] == "video/mp4"
    local_metadata = output_asset["metadata"]["local_processing"]
    assert local_metadata["executor"] == "video_normalize"
    assert local_metadata["source_extension"] == ".avi"
    assert local_metadata["output_format"] == "mp4_h264"

    output_path = Path(output_asset["uri"])
    assert output_path.is_relative_to(output_dir)
    assert output_path.suffix == ".mp4"
    capture = cv2.VideoCapture(str(output_path))
    assert capture.isOpened()
    try:
        assert int(capture.get(cv2.CAP_PROP_FRAME_WIDTH)) == 64
        assert int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT)) == 48
        assert capture.get(cv2.CAP_PROP_FPS) == pytest.approx(4.0, abs=0.1)
        decoded_frames = 0
        while True:
            success, _frame = capture.read()
            if not success:
                break
            decoded_frames += 1
    finally:
        capture.release()
    assert decoded_frames == 4

    metrics = payload["job"]["metrics"]
    assert metrics["input_frame_count"] == 8
    assert metrics["output_frame_count"] == 4
    assert metrics["skipped_frame_count"] == 4
    assert metrics["frame_step"] == 2
    assert metrics["input_fps"] == pytest.approx(8.0, abs=0.1)
    assert metrics["output_fps"] == pytest.approx(4.0, abs=0.1)
    assert metrics["input_duration_seconds"] == pytest.approx(1.0, abs=0.1)
    assert metrics["output_duration_seconds"] == pytest.approx(1.0, abs=0.1)
    assert metrics["input_width"] == 64
    assert metrics["input_height"] == 48
    assert metrics["output_width"] == 64
    assert metrics["output_height"] == 48
    assert metrics["input_size_bytes"] == source_path.stat().st_size
    assert metrics["output_size_bytes"] == output_path.stat().st_size
    assert metrics["compression_ratio"] > 0.0

    lineage = client.get(
        f"/api/assets/{output_asset['asset_id']}/lineage"
    ).json()
    processing = lineage["asset"]["metadata"]["processing"]
    assert processing["name"] == "normalize_video"
    assert processing["version"] == "1.0"
    assert processing["parameters"]["frame_step"] == 2
    assert processing["metrics"]["output_frame_count"] == 4
    assert not list(output_dir.glob("*.partial.mp4"))


def test_local_processing_executor_rejects_corrupt_video_without_partial_output(
    asset_client,
    tmp_path,
):
    client, db = asset_client
    output_dir = tmp_path / "local_processing_outputs"
    _enable_video_local_processing(db, output_dir)
    source_path = tmp_path / "corrupt.avi"
    source_path.write_bytes(b"not-a-video-stream")
    source = client.post(
        "/api/assets",
        json={
            "name": source_path.name,
            "uri": str(source_path),
            "modality": "video",
            "mime_type": "video/x-msvideo",
            "source_type": "upload",
            "status": "ready",
            "metadata": {},
        },
    ).json()
    queued_job = client.post(
        f"/api/assets/{source['asset_id']}/processing-jobs",
        json={
            "operation": {
                "name": "normalize_video",
                "parameters": {},
            }
        },
    ).json()

    execute_response = client.post(
        "/api/assets/processing-jobs/execute-next",
        json={"operator_name": "normalize_video"},
    )

    assert execute_response.status_code == 200, execute_response.text
    payload = execute_response.json()
    assert payload["status"] == "failed"
    assert payload["output_asset"] is None
    assert payload["job"]["job_id"] == queued_job["job_id"]
    assert payload["job"]["error_details"]["exception_type"] == "AssetValidationError"
    assert "opened or decoded" in payload["message"]
    assert not list(output_dir.glob("*.mp4"))
    assert not list(output_dir.glob("*.partial.mp4"))
    assert client.get(f"/api/assets/{source['asset_id']}").json()["status"] == "ready"
    events = client.get(
        f"/api/assets/processing-jobs/{queued_job['job_id']}/events"
    ).json()["items"]
    assert [item["event_type"] for item in events] == [
        "queued",
        "claimed",
        "failed",
    ]


def test_local_processing_executor_extracts_video_keyframes_as_multiple_image_assets(
    asset_client,
    tmp_path,
):
    client, db = asset_client
    output_dir = tmp_path / "local_processing_outputs"
    _enable_video_keyframe_local_processing(db, output_dir)
    source_path = tmp_path / "keyframes.avi"
    _write_test_video(source_path, frame_count=9, fps=9.0, width=80, height=50)
    source_response = client.post(
        "/api/assets",
        json={
            "name": source_path.name,
            "uri": str(source_path),
            "modality": "video",
            "mime_type": "video/x-msvideo",
            "source_type": "upload",
            "status": "ready",
            "metadata": {},
        },
    )
    assert source_response.status_code == 201, source_response.text
    source = source_response.json()
    job_response = client.post(
        f"/api/assets/{source['asset_id']}/processing-jobs",
        json={
            "operation": {
                "name": "extract_video_keyframes",
                "parameters": {"frame_step": 3},
            }
        },
    )
    assert job_response.status_code == 201, job_response.text
    queued_job = job_response.json()

    execute_response = client.post(
        "/api/assets/processing-jobs/execute-next",
        json={"operator_name": "extract_video_keyframes"},
    )

    assert execute_response.status_code == 200, execute_response.text
    payload = execute_response.json()
    assert payload["status"] == "completed", payload
    assert payload["job"]["job_id"] == queued_job["job_id"]
    assert payload["job"]["worker_id"] == "local-video-keyframe-worker"
    assert len(payload["output_assets"]) == 3
    assert payload["output_asset"]["asset_id"] == payload["output_assets"][0]["asset_id"]
    assert payload["job"]["output_asset_id"] == payload["output_asset"]["asset_id"]

    output_ids = [asset["asset_id"] for asset in payload["output_assets"]]
    assert len(set(output_ids)) == 3
    output_paths = [Path(asset["uri"]) for asset in payload["output_assets"]]
    assert len(set(output_paths)) == 3
    for sequence_index, output_asset in enumerate(payload["output_assets"]):
        assert output_asset["parent_asset_id"] == source["asset_id"]
        assert output_asset["modality"] == "image"
        assert output_asset["mime_type"] == "image/jpeg"
        metadata = output_asset["metadata"]["local_processing"]
        assert metadata["executor"] == "video_keyframe_extract"
        assert metadata["source_extension"] == ".avi"
        assert metadata["output_format"] == "jpeg"
        assert metadata["frame_step"] == 3
        assert metadata["output_sequence_index"] == sequence_index
        assert metadata["frame_index"] == sequence_index * 3
        assert output_paths[sequence_index].is_relative_to(output_dir)
        assert output_paths[sequence_index].suffix == ".jpg"
        image = cv2.imread(str(output_paths[sequence_index]))
        assert image is not None
        assert image.shape[:2] == (50, 80)

    metrics = payload["job"]["metrics"]
    assert metrics["input_frame_count"] == 9
    assert metrics["output_frame_count"] == 3
    assert metrics["output_asset_count"] == 3
    assert metrics["frame_step"] == 3
    assert metrics["input_fps"] == pytest.approx(9.0, abs=0.1)
    assert metrics["input_width"] == 80
    assert metrics["input_height"] == 50
    assert metrics["output_asset_ids"] == output_ids
    assert metrics["output_size_bytes"] == sum(path.stat().st_size for path in output_paths)

    parent_lineage = client.get(
        f"/api/assets/{source['asset_id']}/lineage"
    ).json()
    descendant_ids = [item["asset_id"] for item in parent_lineage["descendants"]]
    assert descendant_ids == output_ids
    for output_asset in payload["output_assets"]:
        child_lineage = client.get(
            f"/api/assets/{output_asset['asset_id']}/lineage"
        ).json()
        assert [item["asset_id"] for item in child_lineage["ancestors"]] == [
            source["asset_id"]
        ]
    assert not list(output_dir.glob("*.partial*"))


def test_local_processing_executor_rejects_corrupt_keyframe_video_without_outputs(
    asset_client,
    tmp_path,
):
    client, db = asset_client
    output_dir = tmp_path / "local_processing_outputs"
    _enable_video_keyframe_local_processing(db, output_dir)
    source_path = tmp_path / "corrupt-keyframes.avi"
    source_path.write_bytes(b"not-a-video-stream")
    source = client.post(
        "/api/assets",
        json={
            "name": source_path.name,
            "uri": str(source_path),
            "modality": "video",
            "mime_type": "video/x-msvideo",
            "source_type": "upload",
            "status": "ready",
            "metadata": {},
        },
    ).json()
    queued_job = client.post(
        f"/api/assets/{source['asset_id']}/processing-jobs",
        json={
            "operation": {
                "name": "extract_video_keyframes",
                "parameters": {"frame_step": 3},
            }
        },
    ).json()

    execute_response = client.post(
        "/api/assets/processing-jobs/execute-next",
        json={"operator_name": "extract_video_keyframes"},
    )

    assert execute_response.status_code == 200, execute_response.text
    payload = execute_response.json()
    assert payload["status"] == "failed"
    assert payload["output_asset"] is None
    assert payload["output_assets"] == []
    assert payload["job"]["job_id"] == queued_job["job_id"]
    assert payload["job"]["error_details"]["exception_type"] == "AssetValidationError"
    assert "opened or decoded" in payload["message"]
    assert not list(output_dir.glob("*.jpg"))
    assert not list(output_dir.glob("*.partial*"))
    assert client.get(f"/api/assets/{source['asset_id']}").json()["status"] == "ready"


def test_manifest_dataset_version_preserves_generic_asset_lineage(asset_client):
    client, _db = asset_client
    workspace = client.post(
        "/api/assets/workspaces",
        json={
            "name": "Generic lineage handoff",
            "description": "Training handoff lineage workspace",
            "metadata": {},
        },
    ).json()
    parent = client.post(
        "/api/assets",
        json={
            "name": "raw-ticket.txt",
            "uri": "s3://datasets/raw-ticket.txt",
            "modality": "text",
            "mime_type": "text/plain",
            "source_type": "upload",
            "status": "ready",
            "workspace_id": workspace["workspace_id"],
            "metadata": {"language": "zh"},
        },
    ).json()
    derived = client.post(
        f"/api/assets/{parent['asset_id']}/derivations",
        json={
            "name": "normalized-ticket.txt",
            "uri": "s3://datasets/processed/normalized-ticket.txt",
            "modality": "text",
            "mime_type": "text/plain",
            "metadata": {"encoding": "utf-8"},
            "operation": {
                "name": "normalize_text",
                "version": "1.0",
                "parameters": {"trim_trailing_whitespace": True},
                "metrics": {"output_size_bytes": 128},
            },
        },
    ).json()
    annotation_response = client.post(
        f"/api/assets/{derived['asset_id']}/annotations",
        json={
            "annotation_type": "intent",
            "label": "order_status",
            "payload": {
                "intent": "order_status",
                "evidence": "查询订单状态",
            },
            "source": "human",
        },
    )
    assert annotation_response.status_code == 201, annotation_response.text

    version_response = client.post(
        "/api/integration/dataset-versions/from-current-dataset",
        json={
            "name": "generic-lineage-manifest-v1",
            "description": "Manifest handoff with generic asset lineage.",
            "export_format": "manifest",
            "workspace_id": workspace["workspace_id"],
        },
    )

    assert version_response.status_code == 200, version_response.text
    version = version_response.json()
    assert version["training_ready"] is True
    assert version["workspace_id"] == workspace["workspace_id"]
    assert version["summary"]["sample_count"] == 1
    sample = version["samples"][0]
    assert sample["asset_id"] == derived["asset_id"]
    assert sample["workspace_ids"] == [workspace["workspace_id"]]
    assert sample["lineage"]["parent_asset_id"] == parent["asset_id"]
    assert sample["lineage"]["derived_asset_ids"] == []
    assert sample["lineage"]["processing"]["name"] == "normalize_text"
    assert sample["lineage"]["processing"]["parameters"] == {
        "trim_trailing_whitespace": True,
    }

    zip_path = version["artifacts"]["export"]["path"]
    assert zip_path.endswith(".zip")
    with zipfile.ZipFile(zip_path) as archive:
        manifest_rows = [
            json.loads(line)
            for line in archive.read("manifest.jsonl").decode("utf-8").splitlines()
        ]
        metadata = json.loads(archive.read("dataset.json").decode("utf-8"))

    assert manifest_rows[0]["asset_id"] == derived["asset_id"]
    assert manifest_rows[0]["workspace_ids"] == [workspace["workspace_id"]]
    assert manifest_rows[0]["lineage"]["parent_asset_id"] == parent["asset_id"]
    assert manifest_rows[0]["lineage"]["processing"]["name"] == "normalize_text"
    assert metadata["workspace_id"] == workspace["workspace_id"]
    assert metadata["lineage_sample_count"] == 1
