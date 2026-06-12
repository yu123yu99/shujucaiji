import os
import time
import pytest
import shutil
import threading
from typing import Any
from unittest.mock import MagicMock, patch
from src.config.config_manager import ConfigManager
from src.db.db_manager import DBManager
from src.trainer.task_dispatcher import TrainingTaskDispatcher

class DummyFineTuneRequest:
    def __init__(self, task_id: str, device: str):
        self.task_id = task_id
        self.device = device
        self.model_path = "dummy_model"
        self.backbone = "resnet18"
        self.label_map = "{}"
        self.task_type = "classification"
        self.augment = True
        self.augment_factor = 1.0

def test_high_load_vram_fuse_and_scheduler(tmp_path):
    # 1. 建立临时测试配置和环境
    config = ConfigManager("config.yaml")
    base_test_dir = str(tmp_path)

    if os.path.exists(base_test_dir):
        try:
            shutil.rmtree(base_test_dir)
        except Exception:
            pass

    os.makedirs(base_test_dir, exist_ok=True)
    config.set("database.sqlite_path", os.path.join(base_test_dir, "test_high_load.db"))
    config.set("training.min_free_vram_gb", 4.0) # 设为 4.0 GB 门限
    config.set("training.gpu_lock_file", os.path.join(base_test_dir, "finetune.lock"))

    # 2. 初始化测试数据库
    db = DBManager(config)

    # 3. 准备 Mock 对象以规避真实的深度学习训练环境与 Redis 广播
    mock_cuda_info = {"free_bytes": 1 * 1024**3, "total_bytes": 16 * 1024**3} # 默认 1.0 GB 可用（紧张）

    def mock_mem_get_info(device_idx):
        return mock_cuda_info["free_bytes"], mock_cuda_info["total_bytes"]

    # 模拟 celery 状态回调以拦截前端状态写入，以便我们在内存中记录状态流转
    task_statuses = {}
    def mock_write_training_status(status_dict, task_id):
        if task_id not in task_statuses:
            task_statuses[task_id] = []
        task_statuses[task_id].append(status_dict.get("status"))

    # 模拟真正的微调模型执行，防止耗时阻塞
    def mock_execute_local_sync(self, db_manager: Any, req: Any) -> None:
        from src.trainer.celery_app import write_training_status
        task_id = getattr(req, "task_id", None)
        write_training_status({"status": "training"}, task_id=task_id)
        time.sleep(0.1) # 模拟训练耗时
        write_training_status({"status": "completed"}, task_id=task_id)

    # 4. 应用 Patch 补丁
    with patch("torch.cuda.is_available", return_value=True), \
         patch("torch.cuda.mem_get_info", side_effect=mock_mem_get_info), \
         patch("src.trainer.task_dispatcher.is_redis_available", return_value=False), \
         patch("src.trainer.celery_app.write_training_status", side_effect=mock_write_training_status), \
         patch.object(TrainingTaskDispatcher, "check_system_ram_safe", return_value=(True, "RAM mocked safe")), \
         patch.object(TrainingTaskDispatcher, "_execute_local_sync", mock_execute_local_sync):

        dispatcher = TrainingTaskDispatcher(config)

        # 5. 并发提交两个 CUDA 训练任务
        req1 = DummyFineTuneRequest(task_id="task_gpu_1", device="cuda:0")
        req2 = DummyFineTuneRequest(task_id="task_gpu_2", device="cuda:0")

        # 此时显存极度紧张（1.0 GB < 4.0 GB 门限），两个任务都会被安全加入排队队列中挂起并写入 "waiting" 状态
        dispatcher.dispatch(db, req1)
        dispatcher.dispatch(db, req2)

        # 验证初始状态均写为了 waiting
        time.sleep(0.2) # 留出调度守护线程初始化及首轮轮询的时间
        assert "waiting" in task_statuses.get("task_gpu_1", [])
        assert "waiting" in task_statuses.get("task_gpu_2", [])
        assert "training" not in task_statuses.get("task_gpu_1", [])
        assert "training" not in task_statuses.get("task_gpu_2", [])

        # 6. 模拟显存水位安全恢复（GPU 0 显存恢复为 8.0 GB）
        mock_cuda_info["free_bytes"] = 8 * 1024**3

        # 调度线程应当在下一轮轮询（设为较短休眠，或者等待调度器循环触发）时自动消化任务
        # 我们由于原代码是休眠 5 秒，我们在这里等待 5-6 秒使守护线程开始消费
        print("[Test Scheduler] Waiting for dispatcher queue processing...")
        time.sleep(6.0)

        # 验证两个排队中的任务现在都已依次执行完毕并转为 completed
        assert "training" in task_statuses.get("task_gpu_1", [])
        assert "completed" in task_statuses.get("task_gpu_1", [])
        assert "training" in task_statuses.get("task_gpu_2", [])
        assert "completed" in task_statuses.get("task_gpu_2", [])

        print("[Test Scheduler] Successfully verified task queueing, memory safety fuse, and automated recovery.")

    # 7. 清理测试资源
    db.Session.remove()
    try:
        shutil.rmtree(base_test_dir)
    except Exception:
        pass
