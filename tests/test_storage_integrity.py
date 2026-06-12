from src.checker.storage_integrity import StorageIntegrityChecker
from src.config.config_manager import ConfigManager
from src.db.db_manager import DBManager


def test_storage_integrity_cleans_missing_image_records(tmp_path):
    config = ConfigManager()
    config.set("database.db_type", "sqlite")
    config.set("database.sqlite_path", str(tmp_path / "storage_integrity.db"))

    db = DBManager(config)
    existing_path = tmp_path / "existing.jpg"
    missing_path = tmp_path / "missing.jpg"
    existing_path.write_bytes(b"existing-image")

    existing_id = db.add_image("existing.jpg", str(existing_path))
    missing_id = db.add_image("missing.jpg", str(missing_path))
    db.save_annotations(
        missing_id,
        "detection",
        [{"label": "ghost", "box": [0.0, 0.0, 1.0, 1.0]}],
    )

    checker = StorageIntegrityChecker(config, db)

    scan_report = checker.scan_missing_image_records()
    assert scan_report["missing_count"] == 1
    assert scan_report["missing_images"][0]["id"] == missing_id
    assert scan_report["total_images"] == 2

    cleanup_report = checker.cleanup_missing_image_records()
    assert cleanup_report["deleted_count"] == 1
    assert cleanup_report["deleted_image_ids"] == [missing_id]
    assert db.get_image_by_id(missing_id) == {}
    assert db.get_annotations_for_image(missing_id) == []
    assert db.get_image_by_id(existing_id)["id"] == existing_id

    db.Session.remove()
    db.engine.dispose()


def test_storage_integrity_api_scans_and_requires_cleanup_confirmation(tmp_path):
    from fastapi.testclient import TestClient
    from main import app

    config = ConfigManager()
    config.set("database.db_type", "sqlite")
    config.set("database.sqlite_path", str(tmp_path / "storage_integrity_api.db"))

    db = DBManager(config)
    app.state.config = config
    app.state.db = db

    missing_path = tmp_path / "api_missing.jpg"
    missing_id = db.add_image("api_missing.jpg", str(missing_path))

    client = TestClient(app)

    scan_response = client.get("/api/storage/integrity/missing-images")
    assert scan_response.status_code == 200
    assert scan_response.json()["missing_count"] == 1

    unconfirmed_response = client.post(
        "/api/storage/integrity/cleanup-missing-images",
        json={"confirm": False},
    )
    assert unconfirmed_response.status_code == 200
    assert unconfirmed_response.json()["status"] == "confirmation_required"
    assert db.get_image_by_id(missing_id)["id"] == missing_id

    confirmed_response = client.post(
        "/api/storage/integrity/cleanup-missing-images",
        json={"confirm": True},
    )
    assert confirmed_response.status_code == 200
    assert confirmed_response.json()["deleted_image_ids"] == [missing_id]
    assert db.get_image_by_id(missing_id) == {}

    db.Session.remove()
    db.engine.dispose()


def test_storage_integrity_cleanup_is_not_limited_by_report_size(tmp_path):
    config = ConfigManager()
    config.set("database.db_type", "sqlite")
    config.set("database.sqlite_path", str(tmp_path / "storage_integrity_limit.db"))
    config.set("storage.integrity.report_limit", 1)

    db = DBManager(config)
    missing_ids = [
        db.add_image(f"missing-{index}.jpg", str(tmp_path / f"missing-{index}.jpg"))
        for index in range(3)
    ]

    checker = StorageIntegrityChecker(config, db)
    scan_report = checker.scan_missing_image_records()
    assert scan_report["missing_count"] == 3
    assert len(scan_report["missing_images"]) == 1
    assert scan_report["truncated"] is True

    cleanup_report = checker.cleanup_missing_image_records()
    assert cleanup_report["deleted_count"] == 3
    assert cleanup_report["deleted_image_ids"] == missing_ids

    db.Session.remove()
    db.engine.dispose()


def test_storage_integrity_repairs_missing_video_records(tmp_path):
    config = ConfigManager()
    config.set("database.db_type", "sqlite")
    config.set("database.sqlite_path", str(tmp_path / "storage_integrity_video.db"))

    db = DBManager(config)
    existing_source = tmp_path / "existing.mp4"
    existing_source.write_bytes(b"video")
    missing_source = tmp_path / "missing.mp4"
    missing_processed = tmp_path / "processed.mp4"

    db.add_video_task("missing-source", str(missing_source))
    db.update_video_task(
        "missing-source",
        "completed",
        100,
        "done",
        str(missing_processed),
    )
    db.add_video_task("missing-processed", str(existing_source))
    db.update_video_task(
        "missing-processed",
        "completed",
        100,
        "done",
        str(missing_processed),
    )

    checker = StorageIntegrityChecker(config, db)
    scan_report = checker.scan_missing_video_records()
    assert scan_report["missing_source_count"] == 1
    assert scan_report["missing_processed_count"] == 2

    cleanup_report = checker.cleanup_missing_video_records()
    assert cleanup_report["deleted_task_ids"] == ["missing-source"]
    assert cleanup_report["repaired_task_ids"] == ["missing-processed"]
    assert db.get_video_task_by_id("missing-source") == {}
    assert db.get_video_task_by_id("missing-processed")["status"] == "failed"

    db.Session.remove()
    db.engine.dispose()


def test_storage_integrity_video_api_requires_confirmation(tmp_path):
    from fastapi.testclient import TestClient
    from main import app

    config = ConfigManager()
    config.set("database.db_type", "sqlite")
    config.set("database.sqlite_path", str(tmp_path / "storage_integrity_video_api.db"))

    db = DBManager(config)
    app.state.config = config
    app.state.db = db
    db.add_video_task("missing-video-api", str(tmp_path / "missing-video.mp4"))

    client = TestClient(app)
    scan_response = client.get("/api/storage/integrity/missing-videos")
    assert scan_response.status_code == 200
    assert scan_response.json()["missing_source_count"] == 1

    unconfirmed_response = client.post(
        "/api/storage/integrity/cleanup-missing-videos",
        json={"confirm": False},
    )
    assert unconfirmed_response.status_code == 200
    assert unconfirmed_response.json()["status"] == "confirmation_required"
    assert db.get_video_task_by_id("missing-video-api")

    confirmed_response = client.post(
        "/api/storage/integrity/cleanup-missing-videos",
        json={"confirm": True},
    )
    assert confirmed_response.status_code == 200
    assert confirmed_response.json()["deleted_task_ids"] == ["missing-video-api"]
    assert db.get_video_task_by_id("missing-video-api") == {}

    db.Session.remove()
    db.engine.dispose()
