import concurrent.futures
import uuid

from src.config.config_manager import ConfigManager
from src.db.db_manager import DBManager
from src.db.repositories.annotation_repo import AnnotationRepository
from src.db.repositories.image_repo import ImageRepository
from src.db.repositories.task_repo import TaskRepository


def test_data_pipeline_concurrency_recovers_without_training_runtime(tmp_path):
    """并发覆盖标注写入与视频任务入库，验证通用数据链路可持续工作。"""
    config = ConfigManager("config.yaml")
    config.set("database.db_type", "sqlite")
    config.set("database.allow_sqlite_fallback", True)
    config.set("database.sqlite_path", str(tmp_path / "stress_test.db"))
    config.set("database.journal_mode", "WAL")

    db = DBManager(config)
    image_repo = ImageRepository(db)
    annotation_repo = AnnotationRepository(db)
    task_repo = TaskRepository(db)
    image_id = image_repo.add_image(
        "stress_frame.jpg",
        str(tmp_path / "stress_frame.jpg"),
    )

    write_concurrency = int(config.get("stress_test.write_concurrency", 50))
    video_concurrency = int(config.get("stress_test.crawler_concurrency", 5))

    def write_annotation(index):
        annotation_repo.save_annotations(
            image_id,
            "detection",
            [
                {
                    "label": f"class_{index % 3}",
                    "box": [0.1, 0.1, 0.5, 0.5],
                    "is_ai": False,
                }
            ],
        )
        return "annotation"

    def write_video_task(index):
        task_id = f"stress-video-{uuid.uuid4().hex[:8]}"
        task_repo.add_video_task(task_id, str(tmp_path / f"video-{index}.mp4"))
        task_repo.update_video_task(
            task_id,
            status="completed",
            progress=100.0,
            message="Stored",
        )
        return "video"

    try:
        with concurrent.futures.ThreadPoolExecutor(
            max_workers=write_concurrency + video_concurrency
        ) as executor:
            futures = [
                executor.submit(write_annotation, index)
                for index in range(write_concurrency)
            ]
            futures.extend(
                executor.submit(write_video_task, index)
                for index in range(video_concurrency)
            )
            results = [future.result(timeout=30) for future in futures]

        assert results.count("annotation") == write_concurrency
        assert results.count("video") == video_concurrency
        assert db.get_annotations_for_image(image_id)
        assert len(db.get_all_video_tasks()) == video_concurrency
    finally:
        db.Session.remove()
        db.engine.dispose()
