import importlib
import sys
from pathlib import Path
from unittest.mock import MagicMock


def test_importing_main_does_not_initialize_runtime_services(monkeypatch):
    calls = {"db": 0, "cleanup": 0}

    import src.db.db_manager
    import src.processor.cleanup_worker

    class ExplodingDBManager:
        def __init__(self, *_args, **_kwargs):
            calls["db"] += 1
            raise AssertionError("DBManager must not be created while importing main")

    def exploding_cleanup_worker(*_args, **_kwargs):
        calls["cleanup"] += 1
        raise AssertionError("cleanup worker must not start while importing main")

    monkeypatch.setattr(src.db.db_manager, "DBManager", ExplodingDBManager)
    monkeypatch.setattr(src.processor.cleanup_worker, "start_cleanup_worker", exploding_cleanup_worker)
    sys.modules.pop("main", None)

    imported = importlib.import_module("main")

    assert hasattr(imported, "app")
    assert hasattr(imported, "create_app")
    assert calls == {"db": 0, "cleanup": 0}


def test_initialize_runtime_services_recovers_stale_state(monkeypatch):
    from types import SimpleNamespace
    from src.config.config_manager import ConfigManager
    from src.config.lifespan_manager import initialize_runtime_services

    config = ConfigManager()
    config.set("server.clean_zombie_locks_on_startup", False)
    config.set("server.run_startup_health_checks", False)
    config.set("storage.cleanup.enabled", False)
    config.set("database.task_recovery_timeout_seconds", 300)
    config.set("database.status_retention_seconds", 86400)
    config.set("database.expiring_status_prefixes", ["export_status_"])
    config.set("database.export_status_prefix", "export_status_")

    db = SimpleNamespace(
        recover_stale_processing_tasks=MagicMock(return_value=2),
        delete_expired_statuses=MagicMock(return_value=3),
        delete_missing_export_statuses=MagicMock(return_value=4),
    )
    app = SimpleNamespace(
        state=SimpleNamespace(
            config=config,
            db=db,
            background_services_started=False,
        )
    )
    monkeypatch.setattr(
        "src.processor.cleanup_worker.start_cleanup_worker",
        MagicMock(),
    )

    initialize_runtime_services(app, start_background_workers=True)

    db.recover_stale_processing_tasks.assert_called_once()
    db.delete_expired_statuses.assert_called_once()
    db.delete_missing_export_statuses.assert_called_once_with("export_status_")


def test_application_lifecycle_has_no_in_platform_training_state_hooks():
    source = Path("src/config/lifespan_manager.py").read_text(encoding="utf-8")

    assert "reset_training_status_on_startup" not in source
    assert "_dispatch_cold_reset" not in source
    assert "_rollback_training_status" not in source
    assert "read_training_status" not in source
    assert "write_training_status" not in source
    assert "training.gpu_lock_file" not in source
