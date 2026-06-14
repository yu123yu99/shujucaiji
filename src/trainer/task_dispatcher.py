import json
import socket
import threading
import time
from urllib.parse import urlparse
from typing import Any
from src.config.config_manager import ConfigManager
from src.config.annotation_tasks import (
    FINETUNE_TRAINER_CLASSIFICATION,
    FINETUNE_TRAINER_DETECTION,
    get_finetune_trainer_mode,
)
from src.config.model_roles import resolve_finetune_model_defaults

def is_redis_available(broker_url: str) -> bool:
    """自动检测 Redis MQ 是否可用"""
    try:
        parsed = urlparse(broker_url)
        if parsed.scheme == "redis+sentinel":
            first_node = parsed.netloc.split(",", 1)[0]
            host, port_text = first_node.rsplit(":", 1) if ":" in first_node else (first_node, "26379")
            port = int(port_text)
        else:
            host = parsed.hostname or "127.0.0.1"
            port = parsed.port or 6379
        s = socket.create_connection((host, port), timeout=1.0)
        s.close()
        return True
    except Exception:
        return False

class TrainingTaskDispatcher:
    """
    微调训练任务分发器。
    在 Redis / Celery 集群处于离线状态下，自适应且安全地将训练任务降级分发至本地后台异步线程。
    集成了本地 GPU 显存熔断防爆队列，保障多卡/多并发负载下系统的硬件高可用。
    """
    # 类级别的排队挂起状态机及单例消费守护线程
    _waiting_queue = []
    _queue_lock = threading.Lock()
    _worker_thread = None
    _queue_wakeup = threading.Event()

    def __init__(self, config: ConfigManager):
        self.config = config
        self.broker_url = config.get("celery.broker_url", "redis://127.0.0.1:6379/0")

    @staticmethod
    def check_system_ram_safe(min_free_ram_gb: float) -> tuple:
        """
        核算系统当前空闲物理内存 (RAM) 是否安全。
        返回 (is_safe, msg)。
        """
        try:
            import psutil
            virtual_mem = psutil.virtual_memory()
            free_ram_gb = virtual_mem.available / (1024 ** 3)
            if free_ram_gb < min_free_ram_gb:
                return False, f"系统物理内存 (RAM) 紧张: 剩余 {free_ram_gb:.2f} GB / 安全门限 {min_free_ram_gb:.2f} GB。"
            return True, f"物理内存充裕: 剩余 {free_ram_gb:.2f} GB。"
        except Exception as e:
            return True, f"无法核算系统物理内存: {e}。默认放行。"

    @staticmethod
    def check_gpu_vram_safe(device_str: str, min_free_gb: float) -> tuple:
        """
        核算指定的 GPU 显存余量是否安全。
        返回 (is_safe, msg)。
        """
        if not device_str or "cuda" not in device_str.lower():
            return True, "CPU execution. VRAM limit bypassed."

        try:
            import torch
            if not torch.cuda.is_available():
                return True, "CUDA not available. VRAM check bypassed."

            idx = int(device_str.split(":")[-1]) if ":" in device_str else 0
            # mem_get_info 返回 (free_bytes, total_bytes)
            free_bytes, total_bytes = torch.cuda.mem_get_info(idx)
            free_gb = free_bytes / (1024 ** 3)
            total_gb = total_bytes / (1024 ** 3)

            if free_gb < min_free_gb:
                return False, f"GPU {idx} 显存紧张: 剩余 {free_gb:.2f} GB / 总计 {total_gb:.2f} GB。安全熔断水位门限: {min_free_gb} GB。"
            return True, f"GPU {idx} 显存充足: 剩余 {free_gb:.2f} GB。"
        except Exception as e:
            return True, f"无法通过 PyTorch 核算显存: {e}。默认放行。"

    @staticmethod
    def select_optimal_gpu(config: ConfigManager) -> str:
        """
        根据全局配置中可调度的显卡列表以及显存已分配状况，自动选举出最优（最空闲）的 GPU。
        CUDA 不可用或列表为空时自动退化至默认设备（CPU）。
        """
        fallback_dev = config.get("training.default_device", "cpu")
        try:
            import torch
            if not torch.cuda.is_available():
                return fallback_dev

            gpus = config.get("training.gpus", [])
            if not gpus:
                return fallback_dev

            optimal_device = gpus[0]
            min_allocated = float("inf")

            for device_name in gpus:
                try:
                    if ":" in device_name:
                        idx = int(device_name.split(":")[-1])
                    else:
                        idx = 0

                    # 获取 PyTorch 已分配显存负载进行比较
                    allocated = torch.cuda.memory_allocated(idx)
                    if allocated < min_allocated:
                        min_allocated = allocated
                        optimal_device = device_name
                except Exception:
                    pass
            return optimal_device
        except Exception:
            return fallback_dev

    def dispatch(self, db_manager: Any, req: Any) -> str:
        """
        分发微调训练任务。

        Args:
            db_manager (DBManager): 数据库管理器
            req (FineTuneRequest): 训练请求 payload

        Returns:
            str: "celery" 代表通过 Celery 分布式队列派发，"local" 代表本地降级线程派发
        """
        model_path, backbone = resolve_finetune_model_defaults(
            self.config,
            getattr(req, "task_type", None) or "classification",
            getattr(req, "model_path", None),
            getattr(req, "backbone", None),
        )
        req.model_path = model_path
        req.backbone = backbone

        # 动态多 GPU 调度分配，避免硬编码
        if not getattr(req, "device", None):
            req.device = self.select_optimal_gpu(self.config)
            print(f"[GPU Scheduler] Automatically allocated optimal device: {req.device}")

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
                    device=getattr(req, "device", None),
                    task_id=getattr(req, "task_id", None)
                )
                print(f"Task successfully dispatched to Celery worker. Celery Task ID: {task.id}")
                return "celery"
            except Exception as e:
                print(f"Warning: Celery dispatch failed: {e}. Falling back to local thread...")

        # 降级分发至本地显存防爆等待队列中执行
        self._dispatch_local(db_manager, req)
        return "local"

    def _dispatch_local(self, db_manager: Any, req: Any) -> None:
        """本地守护线程异步微调降级机制（推入等待队列）"""
        task_id = getattr(req, "task_id", None)
        from src.trainer.celery_app import write_training_status

        # 写入初始等待状态，告诉前端正在排队
        write_training_status({
            "status": "waiting",
            "current_epoch": 0,
            "total_epochs": 0,
            "loss": 0.0,
            "accuracy": 0.0,
            "val_loss": 0.0,
            "val_accuracy": 0.0,
            "message": "微调任务已安全加入本地调度队列。正等待核算 GPU 显存水位...",
            "save_path": ""
        }, task_id=task_id)

        with TrainingTaskDispatcher._queue_lock:
            TrainingTaskDispatcher._waiting_queue.append((db_manager, req))
            should_start_worker = (
                not TrainingTaskDispatcher._worker_thread
                or not TrainingTaskDispatcher._worker_thread.is_alive()
            )
            if should_start_worker:
                TrainingTaskDispatcher._worker_thread = threading.Thread(
                    target=TrainingTaskDispatcher._process_queue_worker,
                    args=(self,),
                    daemon=True
                )
                TrainingTaskDispatcher._worker_thread.start()
            else:
                TrainingTaskDispatcher._queue_wakeup.set()

    @classmethod
    def reset_local_queue(cls, wait: bool = True, timeout: float = 6.0) -> None:
        """Clear pending local training tasks and wake the scheduler worker.

        Primarily used by tests and controlled shutdown paths to prevent class-level
        scheduler state from leaking across independent runs.
        """
        with cls._queue_lock:
            cls._waiting_queue.clear()
            worker = cls._worker_thread
            cls._queue_wakeup.set()

        if wait and worker and worker.is_alive() and worker is not threading.current_thread():
            worker.join(timeout=timeout)

        with cls._queue_lock:
            if cls._worker_thread and not cls._worker_thread.is_alive():
                cls._worker_thread = None

    @classmethod
    def _process_queue_worker(cls, dispatcher_instance) -> None:
        """单例本地队列消费工作守护线程"""
        config = dispatcher_instance.config
        min_free_gb = float(config.get("training.min_free_vram_gb", 2.0))

        while True:
            req_to_run = None
            db_mgr_to_run = None

            with cls._queue_lock:
                if not cls._waiting_queue:
                    # 队列已全部清空，消费线程自毁释放，防止常驻开销
                    cls._worker_thread = None
                    break

                # 预检队首任务的 GPU 显存与系统可用物理内存
                db_mgr, req = cls._waiting_queue[0]
                device = getattr(req, "device", "cpu")

                is_vram_safe, vram_msg = cls.check_gpu_vram_safe(device, min_free_gb)

                min_free_ram_gb = float(config.get("training.min_free_ram_gb", 2.0))
                is_ram_safe, ram_msg = cls.check_system_ram_safe(min_free_ram_gb)

                if is_vram_safe and is_ram_safe:
                    # 资源均处于安全水位，弹出开始执行
                    db_mgr_to_run, req_to_run = cls._waiting_queue.pop(0)
                else:
                    # 资源赤字，回写挂起排队状态，防止爆卡 OOM / 爆物理内存
                    task_id = getattr(req, "task_id", None)
                    from src.trainer.celery_app import write_training_status
                    msg = "排队等待算力资源释放中... "
                    if not is_vram_safe:
                        msg += vram_msg
                    if not is_ram_safe:
                        msg += (" " if not is_vram_safe else "") + ram_msg
                    write_training_status({
                        "status": "waiting",
                        "message": msg
                    }, task_id=task_id)

            if req_to_run:
                # 显存充裕，以同步阻塞方式执行此训练，从而保证同一时间只有一个本地微调执行
                try:
                    dispatcher_instance._execute_local_sync(db_mgr_to_run, req_to_run)
                except Exception as ex:
                    print(f"[Local Scheduler] Error running queued local task: {ex}")
            else:
                # 显存暂时紧张，等待下一轮轮询或外部唤醒。
                poll_interval = float(config.get("training.scheduler_poll_interval_seconds", 5.0))
                cls._queue_wakeup.wait(timeout=poll_interval)
                cls._queue_wakeup.clear()

    def _execute_local_sync(self, db_manager: Any, req: Any) -> None:
        """同步执行本地训练逻辑，由 worker 线程安全调用"""
        from src.trainer.celery_app import write_training_status
        task_id = getattr(req, "task_id", None)

        # 写入初始训练状态
        write_training_status({
            "status": "training",
            "current_epoch": 0,
            "total_epochs": 0,
            "loss": 0.0,
            "accuracy": 0.0,
            "val_loss": 0.0,
            "val_accuracy": 0.0,
            "message": "本地微调环境初始化中...",
            "save_path": "",
            "device": getattr(req, "device", "cpu")
        }, task_id=task_id)

        from src.config.file_lock import CrossPlatformFileLock
        from src.trainer.fine_tuner import ClassificationFineTuner
        from src.trainer.detection_tuner import DetectionFineTuner
        from src.inference.pytorch_adapter import PyTorchModelAdapter

        # 引入文件级物理排他锁做最后一道硬件安全守护线
        gpu_lock_path = self.config.get("training.gpu_lock_file", "data/locks/finetune.lock")
        lock = CrossPlatformFileLock(gpu_lock_path)
        if not lock.acquire():
            write_training_status({
                "status": "failed",
                "message": "本地微调失败：GPU 物理排他锁已被其他实例占用。",
                "device": getattr(req, "device", "cpu")
            }, task_id=task_id)
            return

        metrics_history = []
        try:
            # 状态回调钩子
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
                    "message": f"本地微调进行中 ({req.task_type}) 周期 {epoch}/{total_epochs}",
                    "device": getattr(req, "device", "cpu")
                }, task_id=task_id)

            trainer_mode = get_finetune_trainer_mode(req.task_type)
            if trainer_mode == FINETUNE_TRAINER_DETECTION:
                tuner = DetectionFineTuner(self.config, device=getattr(req, "device", None))
                save_path = tuner.tune_from_db(db_manager, req, on_epoch_end=on_epoch_end)
            elif trainer_mode == FINETUNE_TRAINER_CLASSIFICATION:
                adapter = PyTorchModelAdapter(self.config, model_path=req.model_path, backbone=req.backbone, model_type="classification")
                tuner = ClassificationFineTuner(self.config, model=adapter.model, device=getattr(req, "device", None))
                save_path = tuner.tune_from_db(db_manager, req, on_epoch_end=on_epoch_end)
            else:
                raise ValueError(f"Unknown or unsupported fine-tuning task type: {req.task_type}")

            status_data = {
                "status": "completed",
                "message": f"本地训练 ({req.task_type}) 顺利完成。",
                "save_path": save_path,
                "metrics_history": list(metrics_history)
            }
            write_training_status(status_data, task_id=task_id)

            # 物理级落盘 runs 历史数据做长生命周期回溯
            run_data = {
                "task_id": task_id,
                "status": "completed",
                "task_type": req.task_type,
                "backbone": req.backbone,
                "metrics_history": list(metrics_history),
                "message": f"本地微调训练顺利完成。权重保存在: {save_path}",
                "save_path": save_path,
                "completed_at": time.strftime('%Y-%m-%d %H:%M:%S', time.localtime())
            }
            db_manager.set_system_status(f"finetune_run:{task_id}", json.dumps(run_data, ensure_ascii=False))

        except Exception as e:
            status_data = {
                "status": "failed",
                "message": f"本地微调崩盘: {str(e)}",
                "metrics_history": list(metrics_history)
            }
            write_training_status(status_data, task_id=task_id)

            run_data = {
                "task_id": task_id,
                "status": "failed",
                "task_type": req.task_type,
                "backbone": req.backbone,
                "metrics_history": list(metrics_history),
                "message": f"本地微调中途崩盘，原因: {str(e)}",
                "save_path": "",
                "completed_at": time.strftime('%Y-%m-%d %H:%M:%S', time.localtime())
            }
            db_manager.set_system_status(f"finetune_run:{task_id}", json.dumps(run_data, ensure_ascii=False))
        finally:
            lock.release()
            try:
                db_manager.Session.remove()
            except Exception:
                pass
