import os
import json
import time
from typing import Dict, Any, Optional
from src.config.config_manager import ConfigManager

# 后端微调进度状态共享物理缓存键名
STATUS_KEY = "training_status"
TASK_ID_KEY = "current_training_task_id"

def write_training_status(status_dict: dict, task_id: Optional[str] = None):
    """跨进程与分布式节点的训练进度更新，Redis-first 策略。降级时写入关系数据库。"""
    status_dict["last_active_time"] = time.time()
    # 增加任务所有权判定，防止旧/无主异步线程状态覆盖当前最新活跃任务
    if task_id:
        current_id = read_current_training_task_id()
        if current_id and current_id != task_id:
            return
        if "task_id" not in status_dict:
            status_dict["task_id"] = task_id
            
    from src.config.redis_client import get_redis_client
    r = get_redis_client()
    if r is not None:
        try:
            # 存入 Redis，设置 24 小时过期，防止脏数据垃圾残留
            r.set("shujucaiji:training_status", json.dumps(status_dict, ensure_ascii=False), ex=86400)
            return
        except Exception as e:
            print(f"Warning: Failed to write training status to Redis ({e}). Falling back to DB...")

    # 降级：写入关系数据库
    try:
        from src.db.db_manager import DBManager
        db = DBManager(ConfigManager())
        db.set_system_status(STATUS_KEY, json.dumps(status_dict, ensure_ascii=False))
    except Exception as e:
        print(f"Error writing training status to Database: {e}")

def read_training_status() -> dict:
    """跨进程与分布式节点的训练进度读取，Redis-first 策略。降级时从关系数据库获取。"""
    from src.config.redis_client import get_redis_client
    r = get_redis_client()
    if r is not None:
        try:
            val = r.get("shujucaiji:training_status")
            if val:
                return json.loads(val.decode("utf-8"))
        except Exception as e:
            print(f"Warning: Failed to read training status from Redis ({e}). Falling back to DB...")

    # 降级：从关系数据库读取
    try:
        from src.db.db_manager import DBManager
        db = DBManager(ConfigManager())
        val = db.get_system_status(STATUS_KEY)
        if val:
            return json.loads(val)
    except Exception as e:
        print(f"Error reading training status from Database: {e}")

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

def write_current_training_task_id(task_id: str):
    """跨进程与分布式节点的训练任务ID写入，Redis-first 策略。降级时写入关系数据库。"""
    from src.config.redis_client import get_redis_client
    r = get_redis_client()
    if r is not None:
        try:
            r.set("shujucaiji:current_training_task_id", task_id, ex=86400)
            return
        except Exception as e:
            print(f"Warning: Failed to write current_training_task_id to Redis ({e}). Falling back to DB...")

    try:
        from src.db.db_manager import DBManager
        db = DBManager(ConfigManager())
        db.set_system_status(TASK_ID_KEY, task_id)
    except Exception as e:
        print(f"Error writing current_training_task_id to Database: {e}")

def read_current_training_task_id() -> str:
    """跨进程与分布式节点的训练任务ID读取，Redis-first 策略。降级时从关系数据库获取。"""
    from src.config.redis_client import get_redis_client
    r = get_redis_client()
    if r is not None:
        try:
            val = r.get("shujucaiji:current_training_task_id")
            if val:
                return val.decode("utf-8")
        except Exception as e:
            print(f"Warning: Failed to read current_training_task_id from Redis ({e}). Falling back to DB...")

    try:
        from src.db.db_manager import DBManager
        db = DBManager(ConfigManager())
        val = db.get_system_status(TASK_ID_KEY)
        if val:
            return val
    except Exception as e:
        print(f"Error reading current_training_task_id from Database: {e}")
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
        task_ignore_result=config.get("celery.task_ignore_result", False),
        # 分布式可靠性及防积压假死加固参数
        task_acks_late=bool(config.get("celery.task_acks_late", True)),
        task_reject_on_worker_lost=bool(config.get("celery.task_reject_on_worker_lost", True)),
        worker_prefetch_multiplier=int(config.get("celery.worker_prefetch_multiplier", 1)),
        task_track_started=bool(config.get("celery.task_track_started", True)),
        broker_heartbeat=int(config.get("celery.broker_heartbeat", 10))
    )
except Exception as e:
    celery_app = None
    print(f"Warning: Failed to initialize Celery app: {e}")


# --- Celery Worker 存活与心跳监测信号钩子 ---
try:
    from celery.signals import worker_ready, worker_shutdown
    
    @worker_ready.connect
    def on_worker_ready(sender, **kwargs):
        print(f"[Celery Heartbeat] Worker {sender} is ready/online.")
        try:
            from src.config.config_manager import ConfigManager
            from src.db.db_manager import DBManager
            config = ConfigManager()
            db = DBManager(config)
            db.set_system_status(f"celery_worker_status:{sender}", "online")
            
            # 开启守护线程进行定时心跳，防止崩溃导致的状态孤岛
            import threading
            import time
            
            def heartbeat_sender(worker_name):
                hb_db = DBManager(config)
                interval = float(config.get("celery.heartbeat_interval", 10.0))
                while True:
                    try:
                        # 定期发送在线心跳以刷新 updated_at 字段
                        hb_db.set_system_status(f"celery_worker_status:{worker_name}", "online")
                    except Exception as err:
                        print(f"Warning: Failed to send heartbeat for worker {worker_name}: {err}")
                    time.sleep(interval)
                    
            t = threading.Thread(target=heartbeat_sender, args=(sender,), daemon=True)
            t.start()
        except Exception as e:
            print(f"Warning: Failed to log worker ready status and start heartbeat thread: {e}")
            
    @worker_shutdown.connect
    def on_worker_shutdown(sender, **kwargs):
        print(f"[Celery Heartbeat] Worker {sender} is shutting down/offline.")
        try:
            from src.config.config_manager import ConfigManager
            from src.db.db_manager import DBManager
            db = DBManager(ConfigManager())
            db.set_system_status(f"celery_worker_status:{sender}", "offline")
        except Exception as e:
            print(f"Warning: Failed to log worker shutdown status: {e}")
except Exception as sig_err:
    print(f"Warning: Failed to register Celery signal callbacks: {sig_err}")


# --- Celery 异步任务定义 ---
if celery_app is not None:
    @celery_app.task(bind=True, name="tasks.run_celery_finetune_task")
    def run_celery_finetune_task(self, model_path: str, backbone: str, label_map: dict, task_type: str, augment: bool, augment_factor: int, device: Optional[str] = None, task_id: Optional[str] = None):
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
            }, task_id=task_id)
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
        }, task_id=task_id)
        
        metrics_history = []
        try:
            # 进度回调
            def on_epoch_end(epoch: int, total_epochs: int, loss: float, acc: float, val_loss: float, val_acc: float):
                metrics_history.append({
                    "epoch": epoch,
                    "loss": round(loss, 4),
                    "accuracy": round(acc, 2),
                    "val_loss": round(val_loss, 4),
                    "val_accuracy": round(val_acc, 2)
                })
                write_training_status({
                    "status": "training",
                    "current_epoch": epoch,
                    "total_epochs": total_epochs,
                    "loss": round(loss, 4),
                    "accuracy": round(acc, 2),
                    "val_loss": round(val_loss, 4),
                    "val_accuracy": round(val_acc, 2),
                    "metrics_history": list(metrics_history),
                    "message": f"Celery Training ({task_type}) Epoch {epoch}/{total_epochs}"
                }, task_id=task_id)
                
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
                "save_path": save_path,
                "metrics_history": list(metrics_history)
            }, task_id=task_id)
            return save_path
            
        except Exception as e:
            # 针对环境暂时性抖动进行自动重试，提升大规模计算的鲁棒性
            max_retries = int(config.get("celery.max_retries", 3))
            retry_delay = int(config.get("celery.retry_delay", 60))
            if self.request.retries < max_retries:
                print(f"[Celery Task] Exception caught in training. Retrying {self.request.retries + 1}/{max_retries} in {retry_delay}s... Error: {e}")
                # 释放锁，便于下次重试能成功获取锁而不会死锁
                lock.release()
                raise self.retry(exc=e, countdown=retry_delay, max_retries=max_retries)

            write_training_status({
                "status": "failed",
                "message": f"Celery training failed due to error: {str(e)}",
                "metrics_history": list(metrics_history)
            }, task_id=task_id)
            return f"error: {str(e)}"
        finally:
            # 确保锁和DB会话最终无条件释放
            try:
                lock.release()
            except Exception:
                pass
            try:
                db.Session.remove()
            except Exception:
                pass


if celery_app is not None:
    @celery_app.task(bind=True, name="tasks.run_celery_video_task")
    def run_celery_video_task(self, video_path: str, pipeline_configs: list, task_id: str):
        """
        在独立 Celery Worker 进程中执行的长生命周期视频预处理任务。
        """
        try:
            from src.processor.video_dispatcher import run_video_processing_logic
            run_video_processing_logic(video_path, pipeline_configs, task_id)
        except Exception as e:
            # 针对环境暂时性抖动执行自动重试，规避节点级偶发IO阻塞
            from src.config.config_manager import ConfigManager
            config = ConfigManager()
            max_retries = int(config.get("celery.max_retries", 3))
            retry_delay = int(config.get("celery.retry_delay", 60))
            if self.request.retries < max_retries:
                print(f"[Celery Task] Video task exception. Retrying {self.request.retries + 1}/{max_retries} in {retry_delay}s... Error: {e}")
                raise self.retry(exc=e, countdown=retry_delay, max_retries=max_retries)
            # 达到最大重试后，更新视频处理任务状态为失败
            try:
                from src.db.db_manager import DBManager
                db = DBManager(config)
                db.update_video_task(task_id, status='failed', progress=100.0, message=f"Celery processing failed after retries: {e}")
            except Exception:
                pass
            raise e
