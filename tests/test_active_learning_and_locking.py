import os
import shutil
import pytest
from src.config.config_manager import ConfigManager
from src.db.db_manager import DBManager
from src.db.models import ImageModel, AnnotationModel

TEST_DATA_DIR = "data/test_al_lock"
TEST_CONFIG_PATH = "config.yaml"

@pytest.fixture
def clean_db():
    os.makedirs(TEST_DATA_DIR, exist_ok=True)
    config = ConfigManager(TEST_CONFIG_PATH)
    config.set("database.sqlite_path", os.path.join(TEST_DATA_DIR, "test_al_lock.db"))
    config.set("active_learning.max_candidates", 10)
    config.set("active_learning.similarity_filter_threshold", 0.90)
    config.set("active_learning.diversity_threshold", 8)
    
    db_mgr = DBManager(config)
    yield db_mgr
    
    try:
        db_mgr.Session.remove()
        if hasattr(db_mgr, "shm_syncer") and db_mgr.shm_syncer:
            db_mgr.shm_syncer.close()
        db_mgr.engine.dispose()
        import gc
        gc.collect()
        shutil.rmtree(TEST_DATA_DIR, ignore_errors=True)
    except Exception:
        pass

def test_active_learning_recommendation_filtering(clean_db):
    """
    测试主动学习样本推荐中的 BK-Tree 相似度去重过滤。
    """
    db = clean_db
    
    # 1. 插入多张图片，其中两张特征哈希非常接近（海明距离 <= 6，相似度 > 90%）
    # hash1 与 hash2 的汉明距离为 4
    hash1 = "ffff0000ffff0000"
    hash2 = "ffff0000ffff000f" 
    # hash3 与 hash1 的汉明距离为 32 (完全不相似)
    hash3 = "0000ffff0000ffff"
    
    id1 = db.add_image("img1.jpg", "path1")
    id2 = db.add_image("img2.jpg", "path2")
    id3 = db.add_image("img3.jpg", "path3")
    
    # 更新不确定度分数与哈希值
    db.update_image_hash(id1, hash1)
    db.update_image_uncertainty(id1, 0.9)
    
    db.update_image_hash(id2, hash2)
    db.update_image_uncertainty(id2, 0.8) # img2 与 img1 高度相似，且不确定度稍微低一点
    
    db.update_image_hash(id3, hash3)
    db.update_image_uncertainty(id3, 0.7) # img3 虽然不确定度最低，但完全不重复
    
    # 2. 调用智能推荐 limit=2
    # 我们验证去重本身生效。
    recs_limit2 = db.get_active_recommend_images(limit=2)
    rec_ids_limit2 = [r["id"] for r in recs_limit2]
    
    assert len(rec_ids_limit2) == 2
    assert id1 in rec_ids_limit2
    assert id3 in rec_ids_limit2
    assert id2 not in rec_ids_limit2

def test_db_manager_row_locking_logic(clean_db):
    """
    测试数据库行锁逻辑分支的正常运转。
    """
    db = clean_db
    
    id1 = db.add_image("test_lock_mock.jpg", "path_mock")
    
    # 验证在默认 sqlite 下执行 save_annotations/update_image_status 等没有抛出任何语法异常
    db.save_annotations(id1, "detection", [{"label": "cat", "box": [0,0,1,1]}])
    db.update_image_status(id1, "labeled")
    db.update_image_hash(id1, "ffff0000ffff0000")
    db.update_image_uncertainty(id1, 0.95)
    
    # 并发安全测试：直接调用 save_annotations_batch
    batch = [
        {"image_id": id1, "annotation_type": "detection", "annotations": [{"label": "cat", "box": [0,0,1,1]}]}
    ]
    db.save_annotations_batch(batch)
    
    # 验证加锁与解锁
    assert db.lock_image(id1, "test_user") is True
    assert db.unlock_image(id1, "test_user") is True

def test_celery_worker_heartbeat_and_cleanup(clean_db):
    """
    测试 Celery Worker 的状态管理、过期自动剔除与心跳存储。
    """
    db = clean_db
    config = db.config
    
    # 模拟 Worker 上线
    db.set_system_status("celery_worker_status:worker_test_A", "online")
    
    workers = db.get_all_celery_workers()
    assert any(w["name"] == "worker_test_A" and w["status"] == "online" for w in workers)
    
    # 模拟超时（修改更新时间为很久以前）
    from src.db.models import SystemStatusModel
    import datetime
    session = db.Session()
    status_rec = session.get(SystemStatusModel, "celery_worker_status:worker_test_A")
    status_rec.updated_at = datetime.datetime.utcnow() - datetime.timedelta(seconds=100)
    session.commit()
    
    # 运行清理逻辑do_cleanup，校验不活跃 Worker 被物理自动剔除
    from src.processor.cleanup_worker import do_cleanup
    # 将心跳超时设为 10s
    config.set("celery.heartbeat_timeout", 10.0)
    do_cleanup(config)
    
    # 校验已被剔除
    workers_after = db.get_all_celery_workers()
    assert not any(w["name"] == "worker_test_A" for w in workers_after)

def test_camera_calibration_persistence(clean_db):
    """
    测试相机标定配置在数据库和内存中的存取。
    """
    db = clean_db
    
    # 模拟 API 写入标定配置
    import json
    mock_calib = {
        "T": {"x": 0.05, "y": 0.25, "z": -0.85},
        "pitch": 11.5,
        "K": {"fx": 515.0, "fy": 515.0, "cx": 318.0, "cy": 238.0},
        "groundZ": -1.45
    }
    db.set_system_status("camera_calibration", json.dumps(mock_calib))
    
    # 校验读取
    read_val = db.get_system_status("camera_calibration")
    assert read_val is not None
    data = json.loads(read_val)
    assert data["pitch"] == 11.5
    assert data["T"]["y"] == 0.25
