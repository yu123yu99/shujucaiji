#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
FinetuneService (模型微调与生命周期管理服务层)
专门负责微调状态看门狗、排他锁安全管理、模型路径校验、热插拔及量化评估等核心逻辑。
"""
import os
import time
import uuid
import json
from typing import List, Dict, Any, Optional
from fastapi import HTTPException

from src.config.config_manager import ConfigManager
from src.config.file_lock import CrossPlatformFileLock
from src.trainer.celery_app import (
    read_training_status,
    write_training_status,
    write_current_training_task_id,
    read_current_training_task_id
)
from src.trainer.prelabel_dispatcher import get_prelabel_status_dict
from src.inference.model_pool import ModelPool

class FinetuneService:
    def __init__(self, config_manager: ConfigManager):
        self.config = config_manager

    def _busy_training_statuses(self) -> set:
        return {"training", "waiting"}

    def get_training_lock(self) -> CrossPlatformFileLock:
        lock_path = self.config.get("training.gpu_lock_file", "data/locks/finetune.lock")
        return CrossPlatformFileLock(lock_path)

    def verify_model_path_safe(self, model_path: str) -> None:
        """
        安全校验：确保加载的模型路径位于指定的数据模型目录内，防路径穿越及任意敏感文件探测。
        """
        if not model_path:
            return
        model_dir = self.config.get("storage.model_dir", "data/models")

        abs_path = os.path.abspath(model_path)
        abs_model_dir = os.path.abspath(model_dir)

        if os.name == 'nt':
            abs_path_check = abs_path.lower()
            abs_model_dir_check = abs_model_dir.lower()
        else:
            abs_path_check = abs_path
            abs_model_dir_check = abs_model_dir

        prefix = abs_model_dir_check if abs_model_dir_check.endswith(os.sep) else abs_model_dir_check + os.sep
        if not abs_path_check.startswith(prefix) and abs_path_check != abs_model_dir_check:
            raise HTTPException(status_code=403, detail="Access denied. Model path is outside designated models directory.")

    def try_start_finetune_task(self, req: Any, db: Any) -> str:
        """
        排他性地尝试启动模型微调任务。
        原子写入 training 状态并生成 task_id。
        """
        if req.model_path:
            self.verify_model_path_safe(req.model_path)

        # 1. 检测当前是否已有训练在进行 (通过文件状态判定)
        status_info = read_training_status()
        if status_info.get("status") in self._busy_training_statuses():
            raise HTTPException(status_code=400, detail="Another fine-tuning task is already running or scheduled. Please wait for it to complete.")

        # 2. 瞬间加锁尝试，确保排他锁未被其他本地进程或预标注任务独占
        training_lock = self.get_training_lock()
        acquired = training_lock.acquire()
        if not acquired:
            prelabel_status = get_prelabel_status_dict()
            if prelabel_status.get("status") == "processing":
                raise HTTPException(status_code=400, detail="GPU is currently busy running a bulk auto-labeling task. Please wait for it to complete.")
            raise HTTPException(status_code=400, detail="Another fine-tuning task is already running or scheduled. Please wait for it to complete.")

        try:
            # 3. 生成全局唯一的 task_id 并持久化状态标志
            task_id = str(uuid.uuid4())
            write_current_training_task_id(task_id)

            write_training_status({
                "status": "training",
                "current_epoch": 0,
                "total_epochs": 0,
                "loss": 0.0,
                "accuracy": 0.0,
                "val_loss": 0.0,
                "val_accuracy": 0.0,
                "message": "Initializing fine-tuning environment and preparing datasets...",
                "save_path": "",
                "task_id": task_id
            }, task_id=task_id)

            return task_id
        finally:
            # 4. 状态标志原子写入后，立即释放互斥物理文件锁
            training_lock.release()

    def check_and_reset_stale_task(self) -> Dict[str, Any]:
        """
        活性看门狗：如果发现微调状态为 training 且已经超时（>= 45.0s）未活动，则原子重置状态并释放锁。
        """
        status_info = read_training_status()
        if status_info.get("status") in self._busy_training_statuses():
            last_active = status_info.get("last_active_time")
            timeout = float(self.config.get("training.task_watchdog_timeout_seconds", 45.0))
            next_retry_at = status_info.get("next_retry_at")
            stale_after = float(next_retry_at) if next_retry_at else float(last_active or 0)
            if last_active and (time.time() - stale_after) >= timeout:
                status_info = {
                    "status": "idle",
                    "current_epoch": 0,
                    "total_epochs": 0,
                    "loss": 0.0,
                    "accuracy": 0.0,
                    "val_loss": 0.0,
                    "val_accuracy": 0.0,
                    "message": "Detection watch-dog reset: fine-tuning task crashed or timed out.",
                    "save_path": ""
                }
                write_training_status(status_info)
                try:
                    self.get_training_lock().release()
                except Exception:
                    pass
        return status_info

    def get_model_list(self) -> List[Dict[str, Any]]:
        """
        获取本地模型目录中所有 ONNX / PTH 格式的模型权重文件列表。
        """
        model_dir = self.config.get("storage.model_dir", "data/models")
        os.makedirs(model_dir, exist_ok=True)

        allowed_exts = {'.onnx', '.pth', '.pt'}
        models = []

        for filename in os.listdir(model_dir):
            ext = os.path.splitext(filename)[1].lower()
            if ext in allowed_exts:
                file_path = os.path.join(model_dir, filename)
                try:
                    stat = os.stat(file_path)
                    size_mb = round(stat.st_size / (1024 * 1024), 2)
                    mtime = time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(stat.st_mtime))
                except Exception:
                    size_mb = 0.0
                    mtime = "unknown"

                models.append({
                    "filename": filename,
                    "local_path": file_path,
                    "size_mb": size_mb,
                    "updated_at": mtime
                })
        return models

    def read_tail_logs(self, lines: int = 50) -> List[str]:
        """
        安全且零开销地读取运行日志的最后 N 行。
        """
        logs_dir = self.config.get("storage.logs_dir", "data/logs")
        log_file_path = os.path.join(logs_dir, "app.log")

        if not os.path.exists(log_file_path):
            return []

        try:
            with open(log_file_path, "r", encoding="utf-8", errors="ignore") as f:
                all_lines = f.readlines()
                tail_lines = all_lines[-lines:] if len(all_lines) > lines else all_lines
            return [line.strip() for line in tail_lines]
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Failed to read logs: {str(e)}")

    def hot_swap_lora_adapter(self, model_key: str, adapter_name: str, adapter_path: str) -> str:
        """
        挂载 LoRA 模型或增量权重并实现秒级热插拔。
        """
        self.verify_model_path_safe(adapter_path)

        try:
            pool = ModelPool()
            model_instance = pool.get_model(model_key, None)
            if not model_instance:
                raise HTTPException(status_code=404, detail="Base model not found in LRU model pool cache.")

            if hasattr(model_instance, "load_adapter"):
                try:
                    model_instance.load_adapter(adapter_path, adapter_name)
                    model_instance.set_adapter(adapter_name)
                    return f"Successfully hot-swapped LoRA adapter '{adapter_name}'."
                except Exception as peft_ex:
                    raise HTTPException(status_code=400, detail=f"Failed to mount LoRA adapter: {peft_ex}")
            else:
                import torch
                checkpoint = torch.load(adapter_path, map_location="cpu")
                filtered_state = {k: v for k, v in checkpoint.items() if any(hk in k for hk in ["fc", "classifier", "last"])}
                if hasattr(model_instance, "state_dict"):
                    model_instance.load_state_dict(filtered_state, strict=False)
                    return "Successfully hot-swapped Head-Tuning classifier layers."
                else:
                    raise HTTPException(status_code=400, detail="Target model is not a standard PyTorch model, hot-swapping skipped.")
        except Exception as e:
            if isinstance(e, HTTPException):
                raise e
            raise HTTPException(status_code=500, detail=f"Model hot-swapping calculation failed: {str(e)}")
