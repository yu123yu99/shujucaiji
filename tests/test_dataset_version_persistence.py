import hashlib
import json
import zipfile
from pathlib import Path

from src.db.db_manager import DBManager
from src.db import models
from src.integration.dataset_version import DatasetVersionService


class DatasetVersionPersistenceConfig:
    def __init__(self, tmp_path: Path):
        self.values = {
            "database.db_type": "sqlite",
            "database.sqlite_path": str(tmp_path / "dataset-version-persistence.db"),
            "database.journal_mode": "OFF",
            "database.sqlite_journal_fallback_mode": "OFF",
            "database.write_lock_file": str(tmp_path / "locks" / "db_write.lock"),
            "storage.dataset_version_dir": str(tmp_path / "dataset_versions"),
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


def test_dataset_version_creation_persists_relational_snapshot_and_members(tmp_path):
    DatasetVersionModel = getattr(models, "DatasetVersionModel", None)
    DatasetVersionAssetModel = getattr(models, "DatasetVersionAssetModel", None)
    assert DatasetVersionModel is not None
    assert DatasetVersionAssetModel is not None

    config = DatasetVersionPersistenceConfig(tmp_path)
    db = DBManager(config)
    asset_id = "asset_audio_training_sample"
    export_path = tmp_path / "exports" / "pipeline_dataset.zip"
    export_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(export_path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(
            "dataset.json",
            json.dumps({"format": "manifest", "sample_count": 1}),
        )
        archive.writestr(
            "manifest.jsonl",
            json.dumps({"asset_id": asset_id, "archive_path": None}) + "\n",
        )
    asset_uri = "s3://datasets/audio-training-sample.wav"
    db.create_asset(
        {
            "asset_id": asset_id,
            "name": "audio-training-sample.wav",
            "uri": asset_uri,
            "uri_hash": hashlib.sha256(asset_uri.encode("utf-8")).hexdigest(),
            "modality": "audio",
            "mime_type": "audio/wav",
            "status": "labeled",
            "source_type": "external",
            "source_ref": None,
            "parent_asset_id": None,
            "checksum": None,
            "size_bytes": 1024,
            "metadata_json": "{}",
        }
    )
    task_id = "pipeline-relational-version"
    db.set_system_status(
        f"pipeline_manifest_{task_id}",
        json.dumps(
            {
                "task_id": task_id,
                "request": {"export_format": "manifest"},
                "summary": {"export_format": "manifest", "prelabel_count": 0},
                "samples": [
                    {
                        "asset_id": asset_id,
                        "name": "audio-training-sample.wav",
                        "uri": asset_uri,
                        "modality": "audio",
                        "status": "labeled",
                        "annotation_count": 1,
                        "annotation_types": ["transcript"],
                        "labels": ["meeting"],
                        "annotations": [
                            {
                                "annotation_type": "transcript",
                                "label": "meeting",
                                "payload": {"text": "dataset version payload"},
                            }
                        ],
                    }
                ],
                "artifacts": {
                    "export": {"format": "manifest", "path": str(export_path)}
                },
            },
            ensure_ascii=False,
        ),
    )

    try:
        version = DatasetVersionService(config, db).create_from_pipeline(
            task_id,
            "relational manifest v1",
            "Persisted into relational dataset version tables.",
        )
        db.delete_system_status(f"dataset_version_{version['version_id']}")
        service = DatasetVersionService(config, db)

        with db.session_scope() as session:
            row = session.get(DatasetVersionModel, version["version_id"])
            members = (
                session.query(DatasetVersionAssetModel)
                .filter_by(version_id=version["version_id"])
                .order_by(DatasetVersionAssetModel.ordinal.asc())
                .all()
            )

            assert row is not None
            assert row.name == "relational manifest v1"
            assert row.source_type == "pipeline"
            assert row.export_format == "manifest"
            assert row.sample_count == 1
            assert row.annotation_count == 1
            assert row.version_path == version["version_path"]
            assert row.export_path == str(export_path)
            assert json.loads(row.payload_json)["version_id"] == version["version_id"]
            assert len(members) == 1
            assert members[0].asset_id == asset_id
            assert members[0].modality == "audio"
            assert members[0].annotation_count == 1
            assert json.loads(members[0].labels_json) == ["meeting"]
            assert json.loads(members[0].annotation_types_json) == ["transcript"]
            assert (
                json.loads(members[0].sample_json)["annotations"][0]["payload"]["text"]
                == "dataset version payload"
            )

        recovered = service.get_version(version["version_id"])
        listed = service.list_versions()
        assert recovered["version_id"] == version["version_id"]
        assert [item["version_id"] for item in listed] == [version["version_id"]]
        assert Path(recovered["version_path"]).exists()
    finally:
        db.Session.remove()
        db.engine.dispose()
