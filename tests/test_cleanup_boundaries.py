import os
import time


class _FakeConfig:
    def __init__(self, values):
        self._values = values

    def get(self, key, default=None):
        return self._values.get(key, default)


class _FakeConnection:
    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def execute(self, *_args, **_kwargs):
        return []


class _FakeEngine:
    def connect(self):
        return _FakeConnection()


class _FakeDB:
    engine = _FakeEngine()

    def get_all_images(self):
        return []

    def list_assets(self, *, modality=None, status=None, limit, offset, workspace_id=None):
        return {"items": [], "total": 0}

    def get_all_celery_workers(self):
        return []


def _base_cleanup_values(tmp_path, developer_artifacts_enabled=False):
    return {
        "storage.cleanup.file_max_age_seconds": 60,
        "storage.cleanup.preview_max_age_seconds": 60,
        "storage.cleanup.orphan_safe_age_seconds": 60,
        "storage.cleanup.temp_upload_max_age_seconds": 60,
        "storage.cleanup.preview_sample_limit": 20,
        "storage.cleanup.preview_rules.export_package_extensions": [".zip"],
        "storage.cleanup.preview_rules.processed_preview_prefixes": ["proc_"],
        "storage.cleanup.preview_rules.video_status_prefixes": ["video_status_"],
        "storage.cleanup.preview_rules.video_status_extensions": [".json"],
        "storage.cleanup.developer_artifacts.enabled": developer_artifacts_enabled,
        "storage.cleanup.developer_artifacts.cache_enabled": False,
        "storage.raw_data_dir": str(tmp_path / "data" / "raw"),
        "storage.processed_data_dir": str(tmp_path / "data" / "processed"),
        "storage.export_dir": str(tmp_path / "data" / "exports"),
        "storage.runs_dir": str(tmp_path / "data" / "runs"),
        "storage.temp_upload_dir": str(tmp_path / "data" / "temp_uploads"),
        "storage.reports_dir": str(tmp_path / "data" / "reports"),
        "storage.cleanup.reports_to_keep": 3,
        "prelabel.lock_file": str(tmp_path / "data" / "locks" / "prelabel.lock"),
        "storage.logs_dir": str(tmp_path / "data" / "logs"),
        "storage.cleanup.quarantine.enabled": True,
        "storage.cleanup.quarantine.dir": str(tmp_path / "data" / "quarantine"),
        "storage.cleanup.quarantine.audit_log": str(tmp_path / "data" / "logs" / "cleanup_audit.jsonl"),
        "storage.cleanup.quarantine.retention_seconds": 86400,
        "storage.cleanup.quarantine.managed_root_keys": [
            "storage.raw_data_dir",
            "storage.processed_data_dir",
            "storage.export_dir",
            "storage.runs_dir",
            "storage.temp_upload_dir",
            "storage.reports_dir",
        ],
    }


def test_cleanup_does_not_remove_developer_artifacts_unless_enabled(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    old_time = time.time() - 1000

    protected_test_dir = tmp_path / "tests" / "temp_test_keep"
    protected_data_dir = tmp_path / "data" / "test_runs"
    protected_test_dir.mkdir(parents=True)
    protected_data_dir.mkdir(parents=True)
    os.utime(protected_test_dir, (old_time, old_time))
    os.utime(protected_data_dir, (old_time, old_time))

    values = _base_cleanup_values(tmp_path, developer_artifacts_enabled=False)

    from src.processor.cleanup_worker import do_cleanup

    do_cleanup(_FakeConfig(values), db=_FakeDB())

    assert protected_test_dir.exists()
    assert protected_data_dir.exists()


def test_cleanup_preserves_registered_generic_asset_files(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    raw_dir = tmp_path / "data" / "raw"
    raw_dir.mkdir(parents=True)
    registered_asset = raw_dir / "registered-text.txt"
    registered_asset.write_text("training sample", encoding="utf-8")
    old_time = time.time() - 1000
    os.utime(registered_asset, (old_time, old_time))

    class _GenericAssetDB(_FakeDB):
        def list_assets(
            self,
            *,
            modality=None,
            status=None,
            limit,
            offset,
            workspace_id=None,
        ):
            items = [{"asset_id": "asset_text", "uri": str(registered_asset)}]
            return {"items": items[offset : offset + limit], "total": len(items)}

    values = _base_cleanup_values(tmp_path, developer_artifacts_enabled=False)
    values["assets.export_page_size"] = 100

    from src.processor.cleanup_worker import do_cleanup

    cleaned_count = do_cleanup(_FakeConfig(values), db=_GenericAssetDB())

    assert cleaned_count == 0
    assert registered_asset.exists()


def test_cleanup_removes_enabled_cache_artifacts_without_touching_excluded_dirs(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    removable_pycache = tmp_path / "src" / "__pycache__"
    removable_pytest_cache = tmp_path / ".pytest_cache"
    excluded_pycache = tmp_path / ".git" / "__pycache__"
    removable_pycache.mkdir(parents=True)
    removable_pytest_cache.mkdir()
    excluded_pycache.mkdir(parents=True)

    values = _base_cleanup_values(tmp_path, developer_artifacts_enabled=False)
    values.update(
        {
            "storage.cleanup.developer_artifacts.cache_enabled": True,
            "storage.cleanup.developer_artifacts.cache_root": str(tmp_path),
            "storage.cleanup.developer_artifacts.cache_dir_names": ["__pycache__", ".pytest_cache"],
            "storage.cleanup.developer_artifacts.cache_exclude_markers": [str(tmp_path / ".git")],
            "storage.cleanup.developer_artifacts.cache_cooldown_seconds": 0,
        }
    )

    from src.processor.cleanup_worker import do_cleanup

    do_cleanup._last_cache_cleanup_time = 0
    cleaned_count = do_cleanup(_FakeConfig(values), db=_FakeDB())

    assert cleaned_count == 2
    assert not removable_pycache.exists()
    assert not removable_pytest_cache.exists()
    assert excluded_pycache.exists()


def test_cleanup_does_not_remove_source_test_files_matching_residue_markers(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    old_time = time.time() - 1000

    tests_dir = tmp_path / "tests"
    tests_dir.mkdir()
    source_test = tests_dir / "test_cleanup_boundaries.py"
    stale_db = tests_dir / "test_cleanup_leftover.db"
    source_test.write_text("def test_keep_source():\n    assert True\n", encoding="utf-8")
    stale_db.write_bytes(b"sqlite")
    os.utime(source_test, (old_time, old_time))
    os.utime(stale_db, (old_time, old_time))

    values = _base_cleanup_values(tmp_path, developer_artifacts_enabled=True)
    values.update(
        {
            "storage.cleanup.developer_artifacts.tests_dir": str(tests_dir),
            "storage.cleanup.developer_artifacts.test_file_cooldown_seconds": 0,
            "storage.cleanup.developer_artifacts.test_file_extensions": [".db"],
            "storage.cleanup.developer_artifacts.test_file_name_markers": ["test_cleanup"],
            "storage.cleanup.developer_artifacts.test_file_prefixes": ["test_database"],
            "storage.cleanup.developer_artifacts.protected_file_extensions": [".py"],
        }
    )

    from src.processor.cleanup_worker import do_cleanup

    cleaned_count = do_cleanup(_FakeConfig(values), db=_FakeDB())

    assert cleaned_count == 1
    assert source_test.exists()
    assert not stale_db.exists()


def test_cleanup_report_retention_uses_configured_extensions(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    reports_dir = tmp_path / "data" / "reports"
    reports_dir.mkdir(parents=True)
    fresh_report = reports_dir / "fresh_report.md"
    stale_screenshot = reports_dir / "old_ui_capture.png"
    ignored_note = reports_dir / "manual_note.txt"
    fresh_report.write_text("fresh", encoding="utf-8")
    stale_screenshot.write_bytes(b"png")
    ignored_note.write_text("keep", encoding="utf-8")

    now = time.time()
    os.utime(fresh_report, (now, now))
    os.utime(stale_screenshot, (now - 1000, now - 1000))
    os.utime(ignored_note, (now - 2000, now - 2000))

    values = _base_cleanup_values(tmp_path, developer_artifacts_enabled=False)
    values.update(
        {
            "storage.cleanup.reports_to_keep": 1,
            "storage.cleanup.report_extensions": [".md", ".png"],
        }
    )

    from src.processor.cleanup_worker import do_cleanup

    cleaned_count = do_cleanup(_FakeConfig(values), db=_FakeDB())

    assert cleaned_count == 1
    assert fresh_report.exists()
    assert ignored_note.exists()
    assert not stale_screenshot.exists()
    assert list((tmp_path / "data" / "quarantine").rglob("old_ui_capture.png"))


def test_default_cleanup_report_extensions_include_crawler_json_reports():
    import yaml
    from pathlib import Path

    config = yaml.safe_load(Path("config.yaml").read_text(encoding="utf-8"))

    assert ".json" in config["storage"]["cleanup"]["report_extensions"]


def test_cleanup_logs_through_logger_without_stdout(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    export_dir = tmp_path / "data" / "exports"
    export_dir.mkdir(parents=True)
    stale_export = export_dir / "old_export.zip"
    stale_export.write_bytes(b"zip")
    old_time = time.time() - 1000
    os.utime(stale_export, (old_time, old_time))

    values = _base_cleanup_values(tmp_path, developer_artifacts_enabled=False)

    from src.processor.cleanup_worker import do_cleanup

    capsys.readouterr()
    cleaned_count = do_cleanup(_FakeConfig(values), db=_FakeDB())
    captured = capsys.readouterr()

    assert cleaned_count == 1
    assert captured.out == ""
    assert not stale_export.exists()
    assert list((tmp_path / "data" / "quarantine").rglob("old_export.zip"))
    audit_log = tmp_path / "data" / "logs" / "cleanup_audit.jsonl"
    assert "expired_export" in audit_log.read_text(encoding="utf-8")


def test_cleanup_log_event_formats_logger_style_arguments(caplog):
    import logging
    from src.processor.cleanup_worker import _log_cleanup_event

    with caplog.at_level(logging.INFO, logger="src.processor.cleanup_worker"):
        _log_cleanup_event("released %s stale locks", 2)

    assert "released 2 stale locks" in caplog.text
    assert "released %s stale locks 2" not in caplog.text


def test_quarantine_rejects_files_outside_managed_roots(tmp_path):
    from src.storage.quarantine import QuarantineManager

    values = _base_cleanup_values(tmp_path)
    outside = tmp_path / "outside.txt"
    outside.write_text("keep", encoding="utf-8")

    manager = QuarantineManager(_FakeConfig(values))

    try:
        manager.quarantine(outside, reason="test")
    except ValueError as exc:
        assert "managed storage roots" in str(exc)
    else:
        raise AssertionError("outside file should not be quarantined")

    assert outside.exists()


def test_quarantine_purges_only_expired_entries(tmp_path):
    from src.storage.quarantine import QuarantineManager

    values = _base_cleanup_values(tmp_path)
    values["storage.cleanup.quarantine.retention_seconds"] = 60
    raw_dir = tmp_path / "data" / "raw"
    raw_dir.mkdir(parents=True)
    stale = raw_dir / "stale.mp4"
    fresh = raw_dir / "fresh.mp4"
    stale.write_bytes(b"stale")
    fresh.write_bytes(b"fresh")
    manager = QuarantineManager(_FakeConfig(values))
    stale_target = manager.quarantine(stale, reason="stale")
    fresh_target = manager.quarantine(fresh, reason="fresh")
    old_time = time.time() - 120
    os.utime(stale_target.parent, (old_time, old_time))

    assert manager.purge_expired(now=time.time()) == 1
    assert not stale_target.exists()
    assert fresh_target.exists()


def test_quarantine_retention_starts_when_old_source_is_quarantined(tmp_path):
    from src.storage.quarantine import QuarantineManager

    values = _base_cleanup_values(tmp_path)
    values["storage.cleanup.quarantine.retention_seconds"] = 60
    raw_dir = tmp_path / "data" / "raw"
    raw_dir.mkdir(parents=True)
    old_source = raw_dir / "old_source.mp4"
    old_source.write_bytes(b"old")
    old_time = time.time() - 3600
    os.utime(old_source, (old_time, old_time))

    manager = QuarantineManager(_FakeConfig(values))
    target = manager.quarantine(old_source, reason="old_source")

    assert manager.purge_expired(now=time.time()) == 0
    assert target.exists()


def test_storage_hygiene_preview_reports_candidates_without_removing_files(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    now = time.time()

    export_dir = tmp_path / "data" / "exports"
    processed_dir = tmp_path / "data" / "processed"
    reports_dir = tmp_path / "data" / "reports"
    export_dir.mkdir(parents=True)
    processed_dir.mkdir(parents=True)
    reports_dir.mkdir(parents=True)

    stale_export = export_dir / "stale_dataset.zip"
    fresh_export = export_dir / "fresh_dataset.zip"
    stale_preview = processed_dir / "proc_stale_preview.png"
    user_processed_asset = processed_dir / "manual_asset.png"
    fresh_report = reports_dir / "latest_health.md"
    stale_report = reports_dir / "old_health.md"

    stale_export.write_bytes(b"old-export")
    fresh_export.write_bytes(b"fresh-export")
    stale_preview.write_bytes(b"old-preview")
    user_processed_asset.write_bytes(b"user-asset")
    fresh_report.write_text("fresh", encoding="utf-8")
    stale_report.write_text("stale", encoding="utf-8")

    old_time = now - 1000
    for path in (stale_export, stale_preview, stale_report):
        os.utime(path, (old_time, old_time))
    os.utime(fresh_export, (now, now))
    os.utime(user_processed_asset, (old_time, old_time))
    os.utime(fresh_report, (now, now))

    values = _base_cleanup_values(tmp_path, developer_artifacts_enabled=False)
    values.update(
        {
            "storage.cleanup.preview_sample_limit": 5,
            "storage.cleanup.reports_to_keep": 1,
            "storage.cleanup.report_extensions": [".md"],
        }
    )

    from src.processor.storage_hygiene import build_storage_hygiene_preview

    preview = build_storage_hygiene_preview(_FakeConfig(values), now=now)

    assert preview["read_only"] is True
    assert preview["total_candidates"] == 3
    assert preview["total_bytes"] == (
        stale_export.stat().st_size
        + stale_preview.stat().st_size
        + stale_report.stat().st_size
    )

    categories = {item["key"]: item for item in preview["categories"]}
    assert categories["expired_exports"]["count"] == 1
    assert categories["expired_processed_previews"]["count"] == 1
    assert categories["expired_reports"]["count"] == 1

    assert stale_export.exists()
    assert stale_preview.exists()
    assert stale_report.exists()
    assert fresh_export.exists()
    assert user_processed_asset.exists()
    assert fresh_report.exists()


def test_archive_route_exposes_readonly_storage_hygiene_preview(tmp_path):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    values = _base_cleanup_values(tmp_path, developer_artifacts_enabled=False)
    values["storage.cleanup.preview_sample_limit"] = 5

    from src.api.routes.archive import router

    app = FastAPI()
    app.state.config = _FakeConfig(values)
    app.include_router(router)

    response = TestClient(app).get("/archive/storage-hygiene/preview")

    assert response.status_code == 200
    payload = response.json()
    assert payload["read_only"] is True
    assert payload["total_candidates"] == 0
