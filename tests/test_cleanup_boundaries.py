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

    def get_all_celery_workers(self):
        return []


def _base_cleanup_values(tmp_path, developer_artifacts_enabled=False):
    return {
        "storage.cleanup.file_max_age_seconds": 60,
        "storage.cleanup.preview_max_age_seconds": 60,
        "storage.cleanup.orphan_safe_age_seconds": 60,
        "storage.cleanup.temp_upload_max_age_seconds": 60,
        "storage.cleanup.developer_artifacts.enabled": developer_artifacts_enabled,
        "storage.cleanup.developer_artifacts.cache_enabled": False,
        "storage.raw_data_dir": str(tmp_path / "data" / "raw"),
        "storage.processed_data_dir": str(tmp_path / "data" / "processed"),
        "storage.export_dir": str(tmp_path / "data" / "exports"),
        "storage.runs_dir": str(tmp_path / "data" / "runs"),
        "storage.temp_upload_dir": str(tmp_path / "data" / "temp_uploads"),
        "storage.temp_yolo_train_dir": str(tmp_path / "data" / "temp_yolo_train"),
        "training.gpu_lock_file": str(tmp_path / "data" / "locks" / "finetune.lock"),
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
            "storage.temp_yolo_train_dir",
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
