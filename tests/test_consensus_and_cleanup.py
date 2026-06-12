import os
import shutil
import pytest
from src.config.config_manager import ConfigManager
from src.processor.consensus_service import (
    calculate_bbox_iou,
    calculate_polygon_iou,
    ConsensusEvaluator
)

def test_calculate_bbox_iou():
    # 测试完全重合的框
    box1 = [0.1, 0.1, 0.5, 0.5]
    box2 = [0.1, 0.1, 0.5, 0.5]
    assert calculate_bbox_iou(box1, box2) == 1.0

    # 测试完全不相交的框
    box3 = [0.6, 0.6, 0.9, 0.9]
    assert calculate_bbox_iou(box1, box3) == 0.0

    # 测试部分重合的框
    # box1 面积 = 0.4 * 0.4 = 0.16
    # box4 面积 = 0.4 * 0.4 = 0.16
    # 交集 = [0.3, 0.3, 0.5, 0.5] -> 面积 = 0.2 * 0.2 = 0.04
    # 并集 = 0.16 + 0.16 - 0.04 = 0.28
    # IoU = 0.04 / 0.28 = 0.1428...
    box4 = [0.3, 0.3, 0.7, 0.7]
    assert abs(calculate_bbox_iou(box1, box4) - (0.04 / 0.28)) < 1e-4

def test_calculate_polygon_iou():
    # 测试完全相同的多边形 (正方形 [[0.1, 0.1], [0.5, 0.1], [0.5, 0.5], [0.1, 0.5]])
    poly1 = [[0.1, 0.1], [0.5, 0.1], [0.5, 0.5], [0.1, 0.5]]
    poly2 = [[0.1, 0.1], [0.5, 0.1], [0.5, 0.5], [0.1, 0.5]]
    assert abs(calculate_polygon_iou(poly1, poly2) - 1.0) < 0.01

    # 测试不相交的多边形
    poly3 = [[0.6, 0.6], [0.9, 0.6], [0.9, 0.9], [0.6, 0.9]]
    assert calculate_polygon_iou(poly1, poly3) == 0.0

def test_consensus_evaluator():
    config = ConfigManager("config.yaml")
    config.set("training.consensus_iou_threshold", 0.7)
    evaluator = ConsensusEvaluator(config)

    # 版本 1 标注
    anns_v1 = [
        {"label": "car", "box": [0.1, 0.1, 0.5, 0.5]},
        {"label": "person", "box": [0.2, 0.2, 0.4, 0.4]}
    ]

    # 版本 2 标注 (car 有微弱偏差，person 相同)
    anns_v2_ok = [
        {"label": "car", "box": [0.11, 0.1, 0.5, 0.5]},
        {"label": "person", "box": [0.2, 0.2, 0.4, 0.4]}
    ]

    report_ok = evaluator.evaluate_consensus(anns_v1, anns_v2_ok)
    assert report_ok["is_consensus"] is True
    assert report_ok["consensus_score"] > 0.8

    # 版本 3 标注 (car 偏离极大引发冲突，漏标了 person)
    anns_v2_conflict = [
        {"label": "car", "box": [0.3, 0.3, 0.8, 0.8]}
    ]
    report_fail = evaluator.evaluate_consensus(anns_v1, anns_v2_conflict)
    assert report_fail["is_consensus"] is False
    assert len(report_fail["conflicts"]) >= 2  # 一个空间不匹配冲突，一个缺失冲突


def test_storage_cleanup_worker(tmp_path):
    import time
    import shutil
    from src.processor.cleanup_worker import do_cleanup
    from src.db.db_manager import DBManager

    # 1. 建立临时测试配置
    config = ConfigManager("config.yaml")
    base_test_dir = str(tmp_path)

    # 强制物理清除残留的历史测试目录，保证完全隔离
    if os.path.exists(base_test_dir):
        try:
            shutil.rmtree(base_test_dir)
        except Exception:
            pass

    # 覆盖配置项，确保读写的全部都是测试目录，不破坏实际项目数据
    config.set("storage.raw_data_dir", os.path.join(base_test_dir, "raw"))
    config.set("storage.processed_data_dir", os.path.join(base_test_dir, "processed"))
    config.set("storage.export_dir", os.path.join(base_test_dir, "exports"))
    config.set("storage.runs_dir", os.path.join(base_test_dir, "runs"))
    config.set("storage.temp_upload_dir", os.path.join(base_test_dir, "temp_uploads"))
    config.set("storage.cleanup.quarantine.dir", os.path.join(base_test_dir, "quarantine"))
    config.set(
        "storage.cleanup.quarantine.audit_log",
        os.path.join(base_test_dir, "logs", "cleanup_audit.jsonl"),
    )
    config.set("training.gpu_lock_file", os.path.join(base_test_dir, "locks", "finetune.lock"))
    config.set("database.sqlite_path", os.path.join(base_test_dir, "test_db.db"))
    config.set("database.db_type", "sqlite")

    # 清理参数设定（设得小一点，方便测试）
    config.set("storage.cleanup.enabled", True)
    config.set("storage.cleanup.file_max_age_seconds", 60)
    config.set("storage.cleanup.preview_max_age_seconds", 30)
    config.set("storage.cleanup.orphan_safe_age_seconds", 40)
    config.set("storage.cleanup.temp_upload_max_age_seconds", 120)

    # 2. 物理创建测试文件夹
    dirs_to_make = [
        os.path.join(base_test_dir, "raw"),
        os.path.join(base_test_dir, "processed"),
        os.path.join(base_test_dir, "exports"),
        os.path.join(base_test_dir, "runs"),
        os.path.join(base_test_dir, "runs", "detect", "train_old"),
        os.path.join(base_test_dir, "runs", "detect", "train_new"),
        os.path.join(base_test_dir, "temp_uploads", "upload_old_folder"),
        os.path.join(base_test_dir, "temp_uploads", "upload_new_folder"),
        os.path.join(base_test_dir, "locks")
    ]
    for d in dirs_to_make:
        os.makedirs(d, exist_ok=True)

    # 3. 写入测试文件并用 os.utime 篡改时间戳
    now = time.time()

    # 3a. exports
    exp_old = os.path.join(base_test_dir, "exports", "test_old.zip")
    exp_new = os.path.join(base_test_dir, "exports", "test_new.zip")
    with open(exp_old, "w") as f: f.write("old zip")
    with open(exp_new, "w") as f: f.write("new zip")
    os.utime(exp_old, (now - 200, now - 200)) # 200 秒前，已过期 (file_max_age_seconds=60)
    os.utime(exp_new, (now, now))             # 当前，未过期

    # 3b. processed proc_
    proc_old = os.path.join(base_test_dir, "processed", "proc_old.png")
    proc_new = os.path.join(base_test_dir, "processed", "proc_new.png")
    with open(proc_old, "w") as f: f.write("old preview")
    with open(proc_new, "w") as f: f.write("new preview")
    os.utime(proc_old, (now - 100, now - 100)) # 100 秒前，已过期 (preview_max_age_seconds=30)
    os.utime(proc_new, (now, now))             # 当前，未过期

    # 3c. runs JSON 和 YOLO 残留
    run_json_old = os.path.join(base_test_dir, "runs", "video_status_old.json")
    run_json_new = os.path.join(base_test_dir, "runs", "video_status_new.json")
    with open(run_json_old, "w") as f: f.write("old run json")
    with open(run_json_new, "w") as f: f.write("new run json")
    os.utime(run_json_old, (now - 200, now - 200)) # 200 秒前，已过期
    os.utime(run_json_new, (now, now))

    # YOLO 残留子目录中的文件
    yolo_file_old = os.path.join(base_test_dir, "runs", "detect", "train_old", "best.pt")
    yolo_file_new = os.path.join(base_test_dir, "runs", "detect", "train_new", "best.pt")
    with open(yolo_file_old, "w") as f: f.write("old model weights")
    with open(yolo_file_new, "w") as f: f.write("new model weights")
    # 修改时间
    os.utime(yolo_file_old, (now - 200, now - 200))
    os.utime(os.path.join(base_test_dir, "runs", "detect", "train_old"), (now - 200, now - 200))
    os.utime(yolo_file_new, (now, now))
    os.utime(os.path.join(base_test_dir, "runs", "detect", "train_new"), (now, now))

    # 3d. locks 残留物理锁
    lock_file = os.path.join(base_test_dir, "locks", "finetune_unused.lock")
    with open(lock_file, "w") as f: f.write("unlocked")

    # 3e. temp_uploads 过期目录，在内部写入物理占位文件，以确保 Windows 平台下的 utime 精确生效
    upload_old = os.path.join(base_test_dir, "temp_uploads", "upload_old_folder")
    upload_new = os.path.join(base_test_dir, "temp_uploads", "upload_new_folder")

    file_old = os.path.join(upload_old, "part.tmp")
    file_new = os.path.join(upload_new, "part.tmp")
    with open(file_old, "w") as f: f.write("old fragment")
    with open(file_new, "w") as f: f.write("new fragment")

    os.utime(file_old, (now - 300, now - 300))
    os.utime(upload_old, (now - 300, now - 300)) # 300 秒前，已过期 (temp_upload_max_age_seconds=120)
    os.utime(file_new, (now, now))
    os.utime(upload_new, (now, now))

    # 3f. 孤儿文件 vs 合法文件
    orphan_raw = os.path.join(base_test_dir, "raw", "orphan.jpg")
    orphan_proc = os.path.join(base_test_dir, "processed", "orphan_proc.jpg")
    valid_raw = os.path.join(base_test_dir, "raw", "valid.jpg")
    valid_proc = os.path.join(base_test_dir, "processed", "valid_proc.jpg")

    for path in [orphan_raw, orphan_proc, valid_raw, valid_proc]:
        with open(path, "w") as f: f.write("media file content")
        os.utime(path, (now - 100, now - 100)) # 100 秒前，均超过 safe age (orphan_safe_age_seconds=40)

    # 4. 初始化临时数据库并注册 valid 文件
    db = DBManager(config)
    try:
        # A. 注册图片
        db.add_image("valid.jpg", valid_raw)
        # B. 注册视频
        from sqlalchemy import text
        with db.engine.connect() as conn:
            conn.execute(text("INSERT INTO video_tasks (task_id, video_path, processed_video_path, status) VALUES ('task_test_cleanup', 'dummy_video.mp4', :processed, 'completed')"), {"processed": os.path.abspath(valid_proc)})
            conn.commit()
    finally:
        db.Session.remove()

    # 5. 执行清理
    cleaned_count = do_cleanup(config)
    assert cleaned_count > 0

    # 6. 验证清理结果
    # exports 结果
    assert not os.path.exists(exp_old)
    assert os.path.exists(exp_new)

    # processed 结果
    assert not os.path.exists(proc_old)
    assert os.path.exists(proc_new)

    # runs 结果
    assert not os.path.exists(run_json_old)
    assert os.path.exists(run_json_new)
    assert not os.path.exists(os.path.join(base_test_dir, "runs", "detect", "train_old"))
    assert os.path.exists(os.path.join(base_test_dir, "runs", "detect", "train_new"))

    # locks 结果
    assert not os.path.exists(lock_file)

    # temp_uploads 结果
    assert not os.path.exists(upload_old)
    assert os.path.exists(upload_new)

    # 媒体文件结果
    assert not os.path.exists(orphan_raw)
    assert not os.path.exists(orphan_proc)
    assert os.path.exists(valid_raw)
    assert os.path.exists(valid_proc)

    # 7. 清扫临时文件夹
    try:
        shutil.rmtree(base_test_dir)
    except Exception:
        pass
