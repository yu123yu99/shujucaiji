import json
import os
import threading
from typing import Optional

from fastapi import FastAPI

from src.config.config_manager import ConfigManager


class LazyDBManager:
    def __init__(self, config: ConfigManager):
        self._config = config
        self._db = None
        self._lock = threading.RLock()

    def is_initialized(self) -> bool:
        return self._db is not None

    def get_if_initialized(self):
        return self._db

    def get(self):
        with self._lock:
            if self._db is None:
                from src.db.db_manager import DBManager

                self._db = DBManager(self._config)
            return self._db

    def __getattr__(self, name):
        return getattr(self.get(), name)

    def __bool__(self):
        return self.is_initialized()


def _configured_path(config: ConfigManager, key: str) -> Optional[str]:
    value = config.get(key)
    return value if value else None


def configure_runtime_path(config: ConfigManager) -> None:
    bin_dir = _configured_path(config, "server.bin_dir")
    if not bin_dir:
        return

    abs_bin_dir = os.path.abspath(bin_dir)
    if os.path.exists(abs_bin_dir):
        path_parts = os.environ.get("PATH", "").split(os.pathsep)
        if abs_bin_dir not in path_parts:
            os.environ["PATH"] = abs_bin_dir + os.pathsep + os.environ.get("PATH", "")


def kill_project_python_zombies(config: ConfigManager) -> None:
    try:
        import psutil

        current_pid = os.getpid()
        gpu_lock_path = _configured_path(config, "training.gpu_lock_file")
        if not gpu_lock_path:
            return

        locks_dir = os.path.dirname(os.path.abspath(gpu_lock_path))
        if not os.path.exists(locks_dir):
            return

        for filename in os.listdir(locks_dir):
            if not filename.endswith(".lock"):
                continue

            lock_path = os.path.join(locks_dir, filename)
            pid = _read_lock_pid(lock_path)
            if pid <= 0 or pid == current_pid:
                continue

            try:
                proc = psutil.Process(pid)
                if "python" in proc.name().lower():
                    proc.kill()
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass

            try:
                if os.path.exists(lock_path):
                    os.remove(lock_path)
            except OSError:
                pass
    except Exception as exc:
        print(f"Warning: failed to run zombie lock cleanup: {exc}")


def _read_lock_pid(lock_path: str) -> int:
    try:
        with open(lock_path, "r", encoding="utf-8") as handle:
            content = handle.read().strip()
    except OSError:
        return 0

    try:
        if content.startswith("{"):
            data = json.loads(content)
            return int(data.get("pid", 0))
        if ":" in content:
            return int(content.split(":", 1)[0])
        return int(content)
    except (TypeError, ValueError, json.JSONDecodeError):
        return 0


def _resolve_db(app: FastAPI, create: bool):
    db = getattr(app.state, "db", None)
    if isinstance(db, LazyDBManager):
        return db.get() if create else db.get_if_initialized()
    if db is not None:
        return db
    if not create:
        return None

    from src.db.db_manager import DBManager

    resolved = DBManager(app.state.config)
    app.state.db = resolved
    return resolved


def initialize_runtime_services(app: FastAPI, *, start_background_workers: bool = True) -> None:
    config = app.state.config
    configure_runtime_path(config)

    if config.get("server.clean_zombie_locks_on_startup"):
        kill_project_python_zombies(config)

    db = _resolve_db(app, create=True)
    _recover_persistent_state(config, db)

    if start_background_workers and not getattr(app.state, "background_services_started", False):
        from src.processor.cleanup_worker import start_cleanup_worker

        start_cleanup_worker(config, db=db)
        if config.get("server.reset_training_status_on_startup"):
            _dispatch_cold_reset()
        if config.get("server.run_startup_health_checks"):
            _run_startup_checks(app)
        app.state.background_services_started = True


def _recover_persistent_state(config: ConfigManager, db) -> None:
    recovered_tasks = db.recover_stale_processing_tasks(
        timeout_seconds=float(config.get("database.task_recovery_timeout_seconds"))
    )
    deleted_statuses = db.delete_expired_statuses(
        prefixes=list(config.get("database.expiring_status_prefixes") or []),
        max_age_seconds=float(config.get("database.status_retention_seconds")),
    )
    deleted_missing_exports = db.delete_missing_export_statuses(
        str(config.get("database.export_status_prefix"))
    )
    if recovered_tasks:
        print(f"[Startup] Recovered {recovered_tasks} stale video task(s).")
    if deleted_statuses:
        print(f"[Startup] Deleted {deleted_statuses} expired status record(s).")
    if deleted_missing_exports:
        print(
            f"[Startup] Deleted {deleted_missing_exports} export status record(s) "
            "whose archive is missing."
        )


def _dispatch_cold_reset() -> None:
    def async_cold_reset():
        try:
            from src.trainer.celery_app import write_training_status

            write_training_status(
                {
                    "status": "idle",
                    "current_epoch": 0,
                    "total_epochs": 0,
                    "loss": 0.0,
                    "accuracy": 0.0,
                    "val_loss": 0.0,
                    "val_accuracy": 0.0,
                    "message": "System is idle.",
                    "save_path": "",
                }
            )
        except Exception as exc:
            print(f"Warning: async cold reset failed: {exc}")

    threading.Thread(target=async_cold_reset, daemon=True, name="AsyncColdReset").start()


def _run_startup_checks(app: FastAPI) -> None:
    config = app.state.config
    print("[Startup] Checking Redis/Celery connectivity...")

    try:
        from src.config.redis_client import get_redis_client

        redis_client = get_redis_client()
        if redis_client is None or getattr(redis_client, "is_mock", False):
            print("[Startup] Redis is unreachable; async tasks will use degraded local mode.")
        else:
            print("[Startup] Redis is connected.")
    except Exception as exc:
        print(f"Warning: Redis startup check failed: {exc}")

    if not config.get("server.export_bbox_fitter_on_startup"):
        return

    model_dir = _configured_path(config, "storage.model_dir")
    model_filename = _configured_path(config, "models.local.onnx.fitter_model_filename")
    if not model_dir or not model_filename:
        return

    fitter_path = os.path.join(model_dir, model_filename)
    if os.path.exists(fitter_path):
        return

    def async_export_model():
        try:
            from src.inference.export_bbox_fitter import export_default_fitter_model

            os.makedirs(model_dir, exist_ok=True)
            export_default_fitter_model(fitter_path)
            print("[Startup] Client-side bbox fitter model export completed.")
        except Exception as exc:
            print(f"Warning: failed to export fitter model in background: {exc}")

    threading.Thread(target=async_export_model, daemon=True, name="AsyncModelExport").start()


def on_startup(app: FastAPI) -> None:
    from src.config.logger_config import configure_logging

    configure_logging()
    initialize_runtime_services(app, start_background_workers=True)


def on_shutdown(app: FastAPI) -> None:
    print("Shutting down platform server gracefully...")
    config = app.state.config
    db_mgr = _resolve_db(app, create=False)

    try:
        from src.processor.cleanup_worker import stop_cleanup_worker

        stop_cleanup_worker()
    except Exception as exc:
        print(f"Warning: failed to stop cleanup worker during shutdown: {exc}")

    _cleanup_idle_locks(config)
    _rollback_processing_video_tasks(db_mgr)
    _rollback_training_status()
    _close_shared_memory(db_mgr)


def _cleanup_idle_locks(config: ConfigManager) -> None:
    try:
        gpu_lock_path = _configured_path(config, "training.gpu_lock_file")
        if not gpu_lock_path:
            return

        locks_dir = os.path.dirname(os.path.abspath(gpu_lock_path))
        if not os.path.exists(locks_dir):
            return

        from src.config.file_lock import CrossPlatformFileLock

        for filename in os.listdir(locks_dir):
            if not filename.endswith(".lock"):
                continue
            lock_path = os.path.join(locks_dir, filename)
            try:
                test_lock = CrossPlatformFileLock(lock_path)
                if test_lock.acquire(timeout=0.1):
                    test_lock.release()
                    if os.path.exists(lock_path):
                        os.remove(lock_path)
            except Exception:
                pass
    except Exception as exc:
        print(f"Warning: failed to clean idle locks during shutdown: {exc}")


def _rollback_processing_video_tasks(db_mgr) -> None:
    if db_mgr is None:
        return

    try:
        for task in db_mgr.get_all_video_tasks():
            if task["status"] == "processing":
                db_mgr.update_video_task(
                    task_id=task["task_id"],
                    status="failed",
                    progress=task["progress"],
                    message="Server shut down abruptly. Task terminated.",
                )
    except Exception as exc:
        print(f"Warning: failed to rollback video tasks during shutdown: {exc}")


def _rollback_training_status() -> None:
    try:
        from src.trainer.celery_app import read_training_status, write_training_status

        train_status = read_training_status()
        if train_status and train_status.get("status") == "training":
            write_training_status(
                {
                    "status": "failed",
                    "current_epoch": train_status.get("current_epoch", 0),
                    "total_epochs": train_status.get("total_epochs", 0),
                    "loss": train_status.get("loss", 0.0),
                    "accuracy": train_status.get("accuracy", 0.0),
                    "val_loss": train_status.get("val_loss", 0.0),
                    "val_accuracy": train_status.get("val_accuracy", 0.0),
                    "message": "Server shut down abruptly. Fine-tuning terminated.",
                    "save_path": "",
                }
            )
    except Exception as exc:
        print(f"Warning: failed to reset training status during shutdown: {exc}")


def _close_shared_memory(db_mgr) -> None:
    try:
        if db_mgr and getattr(db_mgr, "shm_syncer", None):
            db_mgr.shm_syncer.close(unlink=True)
    except Exception as exc:
        print(f"Warning: failed to unlink shared memory during shutdown: {exc}")
