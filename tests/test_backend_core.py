import os
import shutil
import pytest
import numpy as np
import cv2
from src.config.config_manager import ConfigManager
from src.db.db_manager import DBManager
from src.processor.pipeline import ImageProcessingPipeline

# 声明测试临时数据目录
TEST_CONFIG_PATH = "config.yaml"

@pytest.fixture(scope="module")
def config():
    """获取测试配置单例"""
    mgr = ConfigManager(TEST_CONFIG_PATH)
    return mgr

@pytest.fixture(scope="module")
def test_data_dir(tmp_path_factory):
    return tmp_path_factory.mktemp("backend_core")


@pytest.fixture(scope="module")
def db(config, test_data_dir):
    """获取干净的数据库连接并初始化"""
    os.makedirs(test_data_dir, exist_ok=True)
    # 为测试定制独立的临时数据库路径，防污染生产库
    config.set("database.sqlite_path", os.path.join(test_data_dir, "test_database.db"))
    db_mgr = DBManager(config)
    yield db_mgr
    # 清理测试生成的数据库
    try:
        db_mgr.Session.remove()
        if hasattr(db_mgr, "shm_syncer") and db_mgr.shm_syncer:
            db_mgr.shm_syncer.close()
        db_mgr.engine.dispose()
        import gc
        gc.collect()
        shutil.rmtree(test_data_dir, ignore_errors=True)
    except Exception:
        pass

def test_config_manager(config):
    """测试配置管理器的读取与合并逻辑"""
    assert config.get("server.port") is not None
    assert config.get("logging.level") == "INFO"

    # 测试临时写入与获取
    config.set("test_operator.mock_param", 42)
    assert config.get("test_operator.mock_param") == 42

def test_db_manager_crud(db, test_data_dir):
    """测试数据库图片管理及级联标注读写操作"""
    # 1. 模拟生成图像实体
    raw_img_path = os.path.join(test_data_dir, "test_img.jpg")
    img_array = np.zeros((100, 100, 3), dtype=np.uint8)
    cv2.imwrite(raw_img_path, img_array)

    # 2. 插入图片到数据库
    img_id = db.add_image("test_img.jpg", raw_img_path)
    assert img_id > 0

    # 3. 校验获取
    img_info = db.get_image_by_id(img_id)
    assert img_info["filename"] == "test_img.jpg"
    assert img_info["status"] == "unlabeled"

    # 4. 保存标注并触发状态变迁
    mock_ann = [{"label": "test_class", "box": [0.1, 0.2, 0.5, 0.6], "is_ai": False}]
    db.save_annotations(img_id, "detection", mock_ann)

    # 5. 校验标注是否入库且图片状态变更为 labeled
    anns = db.get_annotations_for_image(img_id)
    assert len(anns) == 1
    assert anns[0]["label"] == "test_class"
    assert anns[0]["box"] == [0.1, 0.2, 0.5, 0.6]

    img_info_after = db.get_image_by_id(img_id)
    assert img_info_after["status"] == "labeled"

    # 6. 删除图片关联及物理文件校验
    success = db.delete_image(img_id)
    assert success is True
    assert not os.path.exists(raw_img_path)

def test_image_processing_pipeline(config):
    """测试处理管道中的各个图像算子链式执行与反射工厂"""
    # 制作测试打底 RGB 彩色图像
    img = np.zeros((200, 200, 3), dtype=np.uint8)
    cv2.circle(img, (100, 100), 50, (255, 255, 255), -1)

    # 构建包含高斯滤波、尺寸缩放与 Canny 边缘算子的流水线
    pipeline_configs = [
        {"type": "gaussian_blur", "params": {"kernel_size": 3, "sigma": 1.0}},
        {"type": "resize", "params": {"width": 100, "height": 100}},
        {"type": "canny_edge", "params": {"threshold1": 100, "threshold2": 200}}
      ]

    pipeline = ImageProcessingPipeline.from_config_list(config, pipeline_configs)
    assert len(pipeline.processors) == 3

    processed = pipeline.execute(img)
    assert processed is not None
    assert processed.shape[0] == 100
    assert processed.shape[1] == 100

def test_bktree_redis_sync(db, test_data_dir):
    """测试跨 Worker 节点下基于 Redis Pub/Sub 订阅广播的 BK-Tree 指纹实时同步机制"""
    # 初始化 BK-Tree
    assert db.bk_tree is not None

    # 模拟新特征哈希注册并触发 publish 广播
    mock_hash = "ffff0000ffff0000"
    img_path = os.path.join(test_data_dir, "redis_sync_img.jpg")
    img_id = db.add_image("redis_sync_img.jpg", img_path)

    # 如果 Redis client 可用，执行广播同步测试
    from src.config.redis_client import get_redis_client
    r = get_redis_client()
    if r is not None:
        import time
        db.update_image_hash(img_id, mock_hash)
        # 等待后台守护监听线程消费 Redis 队列
        time.sleep(0.5)
        # 校验 BK-Tree 是否成功增量吃入新特征指纹
        results = db.bk_tree.search(mock_hash, tolerance=0)
        matched_ids = {result[1] for result in results}
        assert len(results) > 0
        assert img_id in matched_ids

def test_config_manager_concurrent_writes(config):
    """
    测试在高并发多线程写入场景下，ConfigManager 基于 threading.Lock 的线程安全防崩防护。
    """
    import threading
    import random

    errors = []

    def worker(worker_id):
        try:
            for _ in range(50):
                path = f"server.test_thread_{worker_id}_{random.randint(0, 10)}"
                config.set(path, random.randint(100, 999))
                config.get("server.port")
        except Exception as e:
            errors.append(e)

    threads = []
    for i in range(20):
        t = threading.Thread(target=worker, args=(i,))
        threads.append(t)
        t.start()

    for t in threads:
        t.join()

    assert len(errors) == 0, f"ConfigManager concurrent writes raised exceptions: {errors}"

def test_video_task_dispatcher_concurrency_cap(config):
    """
    测试本地降级模式下 VideoTaskDispatcher 线程池的最大并发数限制 (max_workers) 是否正确读取。
    """
    from src.processor.video_dispatcher import VideoTaskDispatcher

    # 动态将最大工作线程数设为 2
    config.set("processors.video_processing.max_workers", 2)

    dispatcher = VideoTaskDispatcher(config)
    executor = dispatcher.get_executor(config)

    # 校验线程池最大工作数限制确实生效
    assert executor._max_workers == 2

def test_prelabel_dispatch_does_not_depend_on_legacy_finetune_lock(
    config, db, monkeypatch, tmp_path
):
    """
    站内训练已禁用，批量预标注只应使用自己的任务锁。
    """
    from src.config.file_lock import CrossPlatformFileLock
    from src.inference import prelabel_dispatcher
    from src.inference.prelabel_dispatcher import AutoPrelabelRequest

    gpu_lock_path = str(tmp_path / "legacy-finetune.lock")
    gpu_lock = CrossPlatformFileLock(gpu_lock_path)
    gpu_lock.release()
    acquired = gpu_lock.acquire()
    assert acquired is True, "Failed to acquire legacy finetune lock for boundary test"

    config.set("models.api.openai.api_key", "sk-fake-key-for-concurrency-test")
    req = AutoPrelabelRequest(
        model_source="api",
        task_type="classification",
        api_provider="openai"
    )

    class DummyBackgroundTasks:
        scheduled = []

        def add_task(self, *args, **kwargs):
            self.scheduled.append((args, kwargs))

    monkeypatch.setattr(prelabel_dispatcher, "is_redis_available", lambda _url: False)
    monkeypatch.setattr(prelabel_dispatcher, "get_prelabel_status_dict", lambda: {"status": "idle"})
    background_tasks = DummyBackgroundTasks()

    try:
        res = prelabel_dispatcher.start_auto_prelabel_dispatcher(
            config,
            db,
            req,
            background_tasks,
        )
    finally:
        gpu_lock.release()

    assert res["status"] == "success"
    assert res["mode"] == "local"
    assert len(background_tasks.scheduled) == 1
