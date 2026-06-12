import json


class FakeRuntimeDB:
    def __init__(self):
        self.status = {}
        self.video_updates = []

    def set_system_status(self, key, value):
        self.status[key] = value

    def get_system_status(self, key):
        return self.status.get(key)

    def update_video_task(self, **kwargs):
        self.video_updates.append(kwargs)


class FakeRuntimeConfig:
    def __init__(self, values=None):
        self.values = values or {}

    def get(self, _key, default=None):
        return self.values.get(_key, default)


def test_write_training_status_uses_runtime_db_when_redis_is_unavailable(monkeypatch):
    from src.runtime.dependencies import clear_runtime_context, set_runtime_context
    from src.trainer import celery_app

    monkeypatch.setattr("src.config.redis_client.get_redis_client", lambda: None)

    class ExplodingDBManager:
        def __init__(self, *_args, **_kwargs):
            raise AssertionError("write_training_status must use runtime db")

    import src.db.db_manager

    monkeypatch.setattr(src.db.db_manager, "DBManager", ExplodingDBManager)

    db = FakeRuntimeDB()
    set_runtime_context(config=FakeRuntimeConfig(), db=db)
    try:
        celery_app.write_training_status({"status": "training", "message": "runtime db"})
    finally:
        clear_runtime_context()

    stored = json.loads(db.get_system_status(celery_app.STATUS_KEY))
    assert stored["status"] == "training"
    assert stored["message"] == "runtime db"
    assert "last_active_time" in stored


def test_write_training_status_does_not_emit_stdout_debug(monkeypatch, capsys):
    from src.runtime.dependencies import clear_runtime_context, set_runtime_context
    from src.trainer import celery_app

    monkeypatch.setattr("src.config.redis_client.get_redis_client", lambda: None)

    db = FakeRuntimeDB()
    set_runtime_context(config=FakeRuntimeConfig({"celery.debug_status_logging": False}), db=db)
    try:
        capsys.readouterr()
        celery_app.write_training_status({"status": "training", "message": "quiet runtime db"})
        captured = capsys.readouterr()
    finally:
        clear_runtime_context()

    assert captured.out == ""


def test_write_video_status_uses_runtime_db(monkeypatch, tmp_path):
    from src.processor import video_dispatcher
    from src.runtime.dependencies import clear_runtime_context, set_runtime_context

    monkeypatch.setattr("src.config.redis_client.get_redis_client", lambda: None)
    monkeypatch.setattr(video_dispatcher, "get_runs_dir", lambda: str(tmp_path))

    class ExplodingDBManager:
        def __init__(self, *_args, **_kwargs):
            raise AssertionError("write_video_status must use runtime db")

    monkeypatch.setattr(video_dispatcher, "DBManager", ExplodingDBManager)

    db = FakeRuntimeDB()
    set_runtime_context(
        config=FakeRuntimeConfig({"storage.cleanup.temp_upload_max_age_seconds": 60}),
        db=db,
    )
    try:
        video_dispatcher.write_video_status(
            "video-task-1",
            {
                "status": "processing",
                "progress": 25.0,
                "message": "runtime video db",
                "processed_video_path": "",
            },
        )
    finally:
        clear_runtime_context()

    assert db.video_updates == [
        {
            "task_id": "video-task-1",
            "status": "processing",
            "progress": 25.0,
            "message": "runtime video db",
            "processed_path": "",
        }
    ]


def test_training_error_classifier_treats_invalid_model_as_non_retriable():
    from src.trainer import celery_app

    assert celery_app._is_retriable_training_error(ValueError("No labeled detection dataset found")) is False
    assert celery_app._is_retriable_training_error(
        RuntimeError("PytorchStreamReader failed reading zip archive: failed finding central directory")
    ) is False
    assert celery_app._is_retriable_training_error(ConnectionError("temporary worker transport failure")) is True


def test_finetune_watchdog_respects_scheduled_retry(monkeypatch):
    import time

    from src.trainer import finetune_service
    from src.trainer.finetune_service import FinetuneService

    now = time.time()
    status = {
        "status": "waiting",
        "message": "retry scheduled",
        "last_active_time": now - 100.0,
        "next_retry_at": now + 30.0,
    }
    written_statuses = []

    monkeypatch.setattr(finetune_service, "read_training_status", lambda: status)
    monkeypatch.setattr(finetune_service, "write_training_status", lambda payload: written_statuses.append(payload))

    service = FinetuneService(FakeRuntimeConfig({"training.task_watchdog_timeout_seconds": 45.0}))

    assert service.check_and_reset_stale_task() is status
    assert written_statuses == []


def test_stale_prelabel_watchdog_uses_runtime_config_for_locks(monkeypatch):
    import time

    from src.runtime.dependencies import clear_runtime_context, set_runtime_context
    from src.trainer import celery_app
    from src.trainer import prelabel_dispatcher

    runtime_config = FakeRuntimeConfig(
        {
            "training.gpu_lock_file": "runtime-gpu.lock",
            "training.prelabel_lock_file": "runtime-prelabel.lock",
        }
    )
    released_prelabel_configs = []
    released_gpu_paths = []
    written_statuses = []

    class FakeLock:
        def release(self):
            return None

    class FakeGpuLock:
        def __init__(self, path):
            self.path = path

        def release(self):
            released_gpu_paths.append(self.path)

    def fake_get_prelabel_lock(config):
        released_prelabel_configs.append(config)
        return FakeLock()

    monkeypatch.setattr(
        celery_app,
        "read_prelabel_status",
        lambda: {"status": "processing", "last_active_time": time.time() - 60},
    )
    monkeypatch.setattr(celery_app, "write_prelabel_status", lambda status: written_statuses.append(status))
    monkeypatch.setattr(prelabel_dispatcher, "get_prelabel_lock", fake_get_prelabel_lock)
    monkeypatch.setattr(prelabel_dispatcher, "CrossPlatformFileLock", FakeGpuLock)

    set_runtime_context(config=runtime_config, db=FakeRuntimeDB())
    try:
        status = prelabel_dispatcher.get_prelabel_status_dict()
    finally:
        clear_runtime_context()

    assert status["status"] == "failed"
    assert written_statuses[0]["status"] == "failed"
    assert released_prelabel_configs == [runtime_config]
    assert released_gpu_paths == ["runtime-gpu.lock"]


def test_processor_default_constructors_use_runtime_config():
    from src.processor.lidar_processor import LidarProcessor
    from src.processor.octree_processor import OctreeProcessor
    from src.processor.projection_processor import ProjectionProcessor
    from src.runtime.dependencies import clear_runtime_context, set_runtime_context

    runtime_config = FakeRuntimeConfig(
        {
            "processors.octree.max_depth": 3,
            "processors.octree.min_points_limit": 10,
        }
    )

    set_runtime_context(config=runtime_config, db=FakeRuntimeDB())
    try:
        assert LidarProcessor().config is runtime_config
        assert OctreeProcessor().config is runtime_config
        assert ProjectionProcessor().config is runtime_config
    finally:
        clear_runtime_context()
