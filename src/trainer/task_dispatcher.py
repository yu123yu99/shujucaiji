import socket
import threading
from urllib.parse import urlparse
from typing import Any
from src.config.config_manager import ConfigManager

def is_redis_available(broker_url: str) -> bool:
    """自动检测 Redis MQ 是否可用"""
    try:
        parsed = urlparse(broker_url)
        host = parsed.hostname or "127.0.0.1"
        port = parsed.port or 6379
        s = socket.create_connection((host, port), timeout=1.0)
        s.close()
        return True
    except Exception:
        return False

class TrainingTaskDispatcher:
    """
    模型训练任务分发器。
    支持自动探测 Redis 状态并进行分布式 Celery 任务或本地降级常驻线程池分发，
    保障系统在有无外置 Redis 队列下均具备 100% 的可用容错性。
    符合 SOLID 依赖倒置与单一职责原则。
    """
    def __init__(self, config_manager: ConfigManager):
        self.config = config_manager
        self.broker_url = self.config.get("celery.broker_url", "redis://127.0.0.1:6379/0")
        
    def dispatch(self, db_manager: Any, req: Any) -> str:
        """
        分发微调训练任务。
        
        Args:
            db_manager (DBManager): 数据库管理器
            req (FineTuneRequest): 训练请求 payload
            
        Returns:
            str: "celery" 代表通过 Celery 分布式队列派发，"local" 代表本地降级线程派发
        """
        use_celery = is_redis_available(self.broker_url)
        
        if use_celery:
            try:
                # 异步导入 Celery 任务，防止 Worker 未就绪时阻塞
                from src.trainer.celery_app import run_celery_finetune_task
                task = run_celery_finetune_task.delay(
                    model_path=req.model_path,
                    backbone=req.backbone,
                    label_map=req.label_map,
                    task_type=req.task_type,
                    augment=req.augment,
                    augment_factor=req.augment_factor,
                    device=getattr(req, "device", None)
                )
                print(f"Task successfully dispatched to Celery worker. Celery Task ID: {task.id}")
                return "celery"
            except Exception as e:
                print(f"Warning: Celery dispatch failed: {e}. Falling back to local thread...")
                
        # 降级分发
        self._dispatch_local(db_manager, req)
        return "local"

    def _dispatch_local(self, db_manager: Any, req: Any) -> None:
        """本地守护线程异步微调降级机制"""
        from src.trainer.celery_app import write_training_status
        
        # 写入初始状态
        write_training_status({
            "status": "training",
            "current_epoch": 0,
            "total_epochs": 0,
            "loss": 0.0,
            "accuracy": 0.0,
            "val_loss": 0.0,
            "val_accuracy": 0.0,
            "message": "Task scheduled in local background thread. Initializing environment...",
            "save_path": ""
        })
        
        def run_local_task():
            from src.config.file_lock import CrossPlatformFileLock
            from src.trainer.fine_tuner import ClassificationFineTuner
            from src.trainer.detection_tuner import DetectionFineTuner
            from src.inference.pytorch_adapter import PyTorchModelAdapter
            
            # 使用文件锁进行并发控制
            lock = CrossPlatformFileLock("data/locks/finetune.lock")
            if not lock.acquire():
                write_training_status({
                    "status": "failed",
                    "message": "Local training failed: Lock already acquired by another process."
                })
                return
                
            try:
                # 状态回传
                def on_epoch_end(epoch: int, total_epochs: int, loss: float, acc: float, val_loss: float, val_acc: float):
                    write_training_status({
                        "status": "training",
                        "current_epoch": epoch,
                        "total_epochs": total_epochs,
                        "loss": round(loss, 4),
                        "accuracy": round(acc, 2),
                        "val_loss": round(val_loss, 4),
                        "val_accuracy": round(val_acc, 2),
                        "message": f"Local Training ({req.task_type}) Epoch {epoch}/{total_epochs}"
                    })
                    
                if req.task_type in ["detection", "segmentation"]:
                    tuner = DetectionFineTuner(self.config, device=getattr(req, "device", None))
                    save_path = tuner.tune_from_db(db_manager, req, on_epoch_end=on_epoch_end)
                else:
                    adapter = PyTorchModelAdapter(self.config, model_path=req.model_path, backbone=req.backbone, model_type="classification")
                    tuner = ClassificationFineTuner(self.config, model=adapter.model, device=getattr(req, "device", None))
                    save_path = tuner.tune_from_db(db_manager, req, on_epoch_end=on_epoch_end)
                    
                write_training_status({
                    "status": "completed",
                    "message": f"Local training ({req.task_type}) completed successfully.",
                    "save_path": save_path
                })
            except Exception as e:
                write_training_status({
                    "status": "failed",
                    "message": f"Local training failed: {str(e)}"
                })
            finally:
                lock.release()
                try:
                    db_manager.Session.remove()
                except Exception:
                    pass
                
        t = threading.Thread(target=run_local_task, daemon=True)
        t.start()
