import os
import json
import time
from typing import Dict, Any, Optional
from src.config.config_manager import ConfigManager

# 后端微调进度状态共享物理缓存文件路径
STATUS_FILE = "data/runs/training_status.json"

def write_training_status(status_dict: dict):
    """跨进程与分布式节点的训练进度更新，Redis-first 策略"""
    from src.config.redis_client import get_redis_client
    r = get_redis_client()
    if r is not None:
        try:
            # 存入 Redis，设置 24 小时过期，防止脏数据垃圾残留
            r.set("shujucaiji:training_status", json.dumps(status_dict, ensure_ascii=False), ex=86400)
            return
        except Exception as e:
            print(f"Warning: Failed to write training status to Redis ({e}). Falling back to local file...")

    os.makedirs(os.path.dirname(STATUS_FILE), exist_ok=True)
    try:
        # 使用临时文件 + 原子重命名避免高频并发写覆盖时损坏 JSON 结构
        temp_file = STATUS_FILE + ".tmp"
        with open(temp_file, "w", encoding="utf-8") as f:
            json.dump(status_dict, f, ensure_ascii=False, indent=2)
        if os.path.exists(STATUS_FILE):
            os.remove(STATUS_FILE)
        os.rename(temp_file, STATUS_FILE)
    except Exception as e:
        print(f"Error writing training status file: {e}")

def read_training_status() -> dict:
    """跨进程与分布式节点的训练进度读取，Redis-first 策略"""
    from src.config.redis_client import get_redis_client
    r = get_redis_client()
    if r is not None:
        try:
            val = r.get("shujucaiji:training_status")
            if val:
                return json.loads(val.decode("utf-8"))
        except Exception as e:
            print(f"Warning: Failed to read training status from Redis ({e}). Falling back to local file...")

    if not os.path.exists(STATUS_FILE):
        return {
            "status": "idle",
            "current_epoch": 0,
            "total_epochs": 0,
            "loss": 0.0,
            "accuracy": 0.0,
            "val_loss": 0.0,
            "val_accuracy": 0.0,
            "message": "System is idle.",
            "save_path": ""
        }
    try:
        with open(STATUS_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {
            "status": "idle",
            "current_epoch": 0,
            "total_epochs": 0,
            "loss": 0.0,
            "accuracy": 0.0,
            "val_loss": 0.0,
            "val_accuracy": 0.0,
            "message": "System is idle.",
            "save_path": ""
        }

# 后端微调任务会话隔离物理缓存文件路径
TASK_ID_FILE = "data/runs/current_training_task_id.txt"

def write_current_training_task_id(task_id: str):
    """跨进程与分布式节点的训练任务ID写入，Redis-first 策略"""
    from src.config.redis_client import get_redis_client
    r = get_redis_client()
    if r is not None:
        try:
            r.set("shujucaiji:current_training_task_id", task_id, ex=86400)
            return
        except Exception as e:
            print(f"Warning: Failed to write current_training_task_id to Redis ({e}). Falling back to local file...")

    os.makedirs(os.path.dirname(TASK_ID_FILE), exist_ok=True)
    try:
        with open(TASK_ID_FILE, "w", encoding="utf-8") as f:
            f.write(task_id)
    except Exception as e:
        print(f"Error writing current_training_task_id file: {e}")

def read_current_training_task_id() -> str:
    """跨进程与分布式节点的训练任务ID读取，Redis-first 策略"""
    from src.config.redis_client import get_redis_client
    r = get_redis_client()
    if r is not None:
        try:
            val = r.get("shujucaiji:current_training_task_id")
            if val:
                return val.decode("utf-8")
        except Exception as e:
            print(f"Warning: Failed to read current_training_task_id from Redis ({e}). Falling back to local file...")

    if not os.path.exists(TASK_ID_FILE):
        return ""
    try:
        with open(TASK_ID_FILE, "r", encoding="utf-8") as f:
            return f.read().strip()
    except Exception:
        return ""

# --- Celery App 实例化 ---
try:
    from celery import Celery
    config = ConfigManager()
    broker_url = config.get("celery.broker_url", "redis://127.0.0.1:6379/0")
    backend_url = config.get("celery.result_backend", "redis://127.0.0.1:6379/0")
    
    celery_app = Celery(
        "shujucaiji_tasks",
        broker=broker_url,
        backend=backend_url
    )
    
    celery_app.conf.update(
        task_serializer="json",
        result_serializer="json",
        accept_content=["json"],
        timezone="Asia/Shanghai",
        enable_utc=True,
        task_ignore_result=config.get("celery.task_ignore_result", False)
    )
except Exception as e:
    celery_app = None
    print(f"Warning: Failed to initialize Celery app: {e}")


# --- Celery 异步任务定义 ---
if celery_app is not None:
    @celery_app.task(name="tasks.run_celery_finetune_task")
    def run_celery_finetune_task(model_path: str, backbone: str, label_map: dict, task_type: str, augment: bool, augment_factor: int, device: Optional[str] = None):
        """
        在独立 Celery Worker 进程中执行的长生命周期微调任务。
        利用 SQLAlchemy 独立连接进行标注读取，并通过文件同步状态。
        """
        # 动态导入，避免 Worker 进程全局初始化时的循环依赖
        from src.config.config_manager import ConfigManager
        from src.db.db_manager import DBManager
        from src.config.file_lock import CrossPlatformFileLock
        from src.trainer.fine_tuner import ClassificationFineTuner
        from src.trainer.detection_tuner import DetectionFineTuner
        from src.inference.pytorch_adapter import PyTorchModelAdapter
        
        config = ConfigManager()
        db = DBManager(config)
        
        # 1. 物理加锁，保证独占显卡
        lock = CrossPlatformFileLock("data/locks/finetune.lock")
        if not lock.acquire():
            write_training_status({
                "status": "failed",
                "message": "Finetuning lock is already acquired by another worker."
            })
            return "lock_failed"
            
        write_training_status({
            "status": "training",
            "current_epoch": 0,
            "total_epochs": 0,
            "loss": 0.0,
            "accuracy": 0.0,
            "val_loss": 0.0,
            "val_accuracy": 0.0,
            "message": "Celery worker task scheduled. Preparing dataset...",
            "save_path": ""
        })
        
        try:
            # 进度回调
            def on_epoch_end(epoch: int, total_epochs: int, loss: float, acc: float, val_loss: float, val_acc: float):
                write_training_status({
                    "status": "training",
                    "current_epoch": epoch,
                    "total_epochs": total_epochs,
                    "loss": round(loss, 4),
                    "accuracy": round(acc, 2),
                    "val_loss": round(val_loss, 4),
                    "val_accuracy": round(val_acc, 2),
                    "message": f"Celery Training ({task_type}) Epoch {epoch}/{total_epochs}"
                })
                
            # 2. 模拟 Request
            class DummyRequest:
                def __init__(self):
                    self.model_path = model_path
                    self.backbone = backbone
                    self.label_map = label_map
                    self.task_type = task_type
                    self.augment = augment
                    self.augment_factor = augment_factor
                    self.device = device
            req = DummyRequest()
            
            # 3. 运行微调并触发 ONNX 导出
            if task_type in ["detection", "segmentation"]:
                tuner = DetectionFineTuner(config, device=device)
                save_path = tuner.tune_from_db(db, req, on_epoch_end=on_epoch_end)
            else:
                adapter = PyTorchModelAdapter(config, model_path=model_path, backbone=backbone, model_type="classification")
                tuner = ClassificationFineTuner(config, model=adapter.model, device=device)
                save_path = tuner.tune_from_db(db, req, on_epoch_end=on_epoch_end)
                
            write_training_status({
                "status": "completed",
                "message": f"Celery training ({task_type}) completed successfully.",
                "save_path": save_path
            })
            return save_path
            
        except Exception as e:
            write_training_status({
                "status": "failed",
                "message": f"Celery training failed due to error: {str(e)}"
            })
            return f"error: {str(e)}"
        finally:
            lock.release()
            try:
                db.Session.remove()
            except Exception:
                pass


if celery_app is not None:
    @celery_app.task(name="tasks.run_celery_video_task")
    def run_celery_video_task(video_path: str, pipeline_configs: list, task_id: str):
        """
        在独立 Celery Worker 进程中执行的长生命周期视频预处理任务。
        """
        from src.processor.video_dispatcher import run_video_processing_logic
        run_video_processing_logic(video_path, pipeline_configs, task_id)
