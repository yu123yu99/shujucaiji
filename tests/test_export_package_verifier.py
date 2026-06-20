import importlib
import json
import zipfile


class PackageVerifierConfig:
    def __init__(self):
        self.values = {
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


def _verifier():
    module = importlib.import_module("src.exporter.package_verifier")
    return module.ExportPackageVerifier(PackageVerifierConfig())


def _write_manifest_zip(path, rows, *, metadata_count=None, extra_entries=None):
    metadata = {
        "format": "manifest",
        "schema_version": "1.0",
        "sample_count": len(rows) if metadata_count is None else metadata_count,
    }
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("dataset.json", json.dumps(metadata))
        archive.writestr(
            "manifest.jsonl",
            "\n".join(json.dumps(row) for row in rows) + "\n",
        )
        for name, content in (extra_entries or {}).items():
            archive.writestr(name, content)


def test_export_package_verifier_accepts_consistent_manifest_zip(tmp_path):
    package_path = tmp_path / "manifest.zip"
    rows = [
        {
            "asset_id": "asset_a",
            "archive_path": "assets/text/asset_a.txt",
            "annotations": [{"annotation_type": "intent"}],
        },
        {
            "asset_id": "asset_b",
            "archive_path": None,
            "annotations": [{"annotation_type": "topic"}],
        },
    ]
    _write_manifest_zip(
        package_path,
        rows,
        extra_entries={"assets/text/asset_a.txt": b"sample"},
    )

    report = _verifier().verify(
        package_path,
        format_type="manifest",
        expected_samples=[{"asset_id": "asset_a"}, {"asset_id": "asset_b"}],
    )

    assert report["valid"] is True
    assert report["errors"] == []
    assert report["format"] == "manifest"
    assert report["entry_count"] == 3
    assert report["manifest_sample_count"] == 2
    assert report["expected_sample_count"] == 2
    assert report["size_bytes"] > 0
    assert len(report["sha256"]) == 64
    assert all(report["checks"].values())


def test_export_package_verifier_rejects_unsafe_archive_path(tmp_path):
    package_path = tmp_path / "unsafe.zip"
    with zipfile.ZipFile(package_path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("../escape.txt", b"escape")

    report = _verifier().verify(
        package_path,
        format_type="yolo",
        expected_samples=[],
    )

    assert report["valid"] is False
    assert report["checks"]["archive_paths_safe"] is False
    assert {error["code"] for error in report["errors"]} == {
        "unsafe_archive_path"
    }


def test_export_package_verifier_rejects_corrupt_zip(tmp_path):
    package_path = tmp_path / "corrupt.zip"
    package_path.write_bytes(b"not a zip archive")

    report = _verifier().verify(
        package_path,
        format_type="coco",
        expected_samples=[],
    )

    assert report["valid"] is False
    assert report["checks"]["zip_readable"] is False
    assert {error["code"] for error in report["errors"]} == {"invalid_zip"}


def test_export_package_verifier_rejects_inconsistent_manifest(tmp_path):
    package_path = tmp_path / "inconsistent.zip"
    _write_manifest_zip(
        package_path,
        [
            {
                "asset_id": "asset_a",
                "archive_path": "assets/text/missing.txt",
                "annotations": [],
            },
            {
                "asset_id": "asset_a",
                "archive_path": None,
                "annotations": [],
            },
        ],
    )

    report = _verifier().verify(
        package_path,
        format_type="manifest",
        expected_samples=[{"asset_id": "asset_a"}, {"asset_id": "asset_b"}],
    )

    assert report["valid"] is False
    assert report["checks"]["asset_ids_unique"] is False
    assert report["checks"]["expected_assets_match"] is False
    assert report["checks"]["archive_references_complete"] is False
    assert {error["code"] for error in report["errors"]} == {
        "duplicate_asset_id",
        "expected_asset_mismatch",
        "missing_archive_asset",
    }
