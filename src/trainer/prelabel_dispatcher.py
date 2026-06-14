import os
import threading
import time
import uuid
import math
from typing import Dict, Any, List, Optional
from pydantic import BaseModel
from src.config.config_manager import ConfigManager
from src.db.db_manager import DBManager
from src.config.file_lock import CrossPlatformFileLock
from src.inference.api_adapter import APIModelAdapter
from src.inference.onnx_adapter import ONNXModelAdapter
from src.inference.pytorch_adapter import PyTorchModelAdapter
from src.runtime.dependencies import get_runtime_config
from src.config.annotation_tasks import (
    PREDICTION_CLASSIFICATION,
    PREDICTION_DETECTION,
    get_prelabel_prediction_mode,
    get_prelabel_task_keys,
)

# Pydantic 校验模型，移至此解耦，方便 API 层直接导入
class AutoPrelabelRequest(BaseModel):
    model_source: str
    task_type: str
    model_path: Optional[str] = None
    backbone: Optional[str] = None
    api_provider: Optional[str] = None
    confidence_threshold: Optional[float] = 0.25  # 伪标签筛选置信度阈值

_ALLOWED_PRELABEL_MODEL_SOURCES = {"api", "onnx", "pytorch"}
_ALLOWED_PRELABEL_TASK_TYPES = get_prelabel_task_keys()
_LOCAL_PRELABEL_MODEL_SOURCES = {"onnx", "pytorch"}


def validate_auto_prelabel_request(req: AutoPrelabelRequest) -> Optional[str]:
    if req.model_source not in _ALLOWED_PRELABEL_MODEL_SOURCES:
        return f"Unknown model source: {req.model_source}"
    if get_prelabel_prediction_mode(req.task_type) is None:
        supported = ", ".join(sorted(_ALLOWED_PRELABEL_TASK_TYPES))
        return f"Unknown or unsupported pre-label task type: {req.task_type}. Supported: {supported}"
    if req.model_source in _LOCAL_PRELABEL_MODEL_SOURCES and not req.model_path:
        return f"model_path is required for {req.model_source} pre-labeling."
    return None


def get_prelabel_lock(config: ConfigManager) -> CrossPlatformFileLock:
    lock_path = config.get("training.prelabel_lock_file", "data/locks/prelabel.lock")
    return CrossPlatformFileLock(lock_path)

_auto_prelabel_status = {
    "status": "idle",
    "total_images": 0,
    "processed_images": 0,
    "message": "System is idle.",
    "error_count": 0
}

def run_auto_prelabel_task(config: ConfigManager, db: DBManager, req: AutoPrelabelRequest, lock: CrossPlatformFileLock, gpu_lock: Optional[CrossPlatformFileLock] = None, celery_task_id: Optional[str] = None):
    global _auto_prelabel_status

    def update_status_helper(status_dict: dict):
        global _auto_prelabel_status
        _auto_prelabel_status.update(status_dict)
        from src.trainer.celery_app import write_prelabel_status
        write_prelabel_status(_auto_prelabel_status, task_id=celery_task_id)

    # 1. 过滤已标注图片，并增加断点续传偏移判断（自动跳过已包含 AI 伪标签的图片）
    all_images = db.get_all_images()
    unlabeled_images = []
    for img in all_images:
        if img["status"] != "unlabeled":
            continue
        anns = db.get_annotations_for_image(img["id"])
        if any(ann.get("is_ai_prelabeled") for ann in anns):
            continue
        unlabeled_images.append(img)

    if not unlabeled_images:
        update_status_helper({
            "status": "completed",
            "message": "No unlabeled images found. Auto pre-labeling completed immediately.",
            "total_images": 0,
            "processed_images": 0
        })
        lock.release()
        if gpu_lock is not None:
            gpu_lock.release()
        return

    update_status_helper({
        "status": "processing",
        "total_images": len(unlabeled_images),
        "processed_images": 0,
        "message": "Initializing model adapter for bulk pre-labeling...",
        "error_count": 0,
        "last_active_time": time.time()
    })

    try:
        # 2. 动态构造适配器
        if req.model_source == 'api':
            adapter = APIModelAdapter(config, provider=req.api_provider)
        elif req.model_source == 'onnx':
            if not req.model_path:
                raise ValueError("model_path is required for ONNX inference.")
            adapter = ONNXModelAdapter(config, req.model_path, model_type=req.task_type)
        elif req.model_source == 'pytorch':
            if not req.model_path:
                raise ValueError("model_path is required for PyTorch inference.")
            adapter = PyTorchModelAdapter(
                config,
                model_path=req.model_path,
                backbone=req.backbone,
                model_type=req.task_type
            )
        else:
            raise ValueError(f"Unknown model source: {req.model_source}")

        # 3. 循环处理并使用批量事务写入
        processed_count = 0
        err_count = 0

        batch_size = int(config.get("training.auto_prelabel_batch_size", 20))
        batch_annotations = []

        for idx, img_info in enumerate(unlabeled_images):
            img_id = img_info["id"]
            img_path = img_info["local_path"]

            # API 速率自适应保护限速器：在连续处理大模型 API 请求时，进行防 TPM/RPM 撞墙的自适应延迟睡眠
            if idx > 0 and req.model_source == 'api':
                rate_limit_delay = float(config.get("models.api.rate_limit.request_delay_seconds", 0.8))
                time.sleep(rate_limit_delay)

            update_status_helper({
                "status": "processing",
                "processed_images": processed_count,
                "error_count": err_count,
                "message": f"Processing image {idx+1}/{len(unlabeled_images)}: {img_info['filename']}",
                "last_active_time": time.time()
            })

            try:
                uncertainty = 0.0
                from src.trainer.active_evaluator import evaluate_image_active_learning_score

                prediction_mode = get_prelabel_prediction_mode(req.task_type)
                if prediction_mode == PREDICTION_CLASSIFICATION:
                    pred = adapter.predict_classification(img_path)
                    conf = pred.get("confidence", 0.0)

                    # 委托给 active_evaluator 进行概率分布的熵计算与不确定度评分
                    uncertainty = evaluate_image_active_learning_score('classification', [{"confidence": conf}])

                    batch_annotations.append({
                        "image_id": img_id,
                        "annotation_type": 'classification',
                        "annotations": [{"label": pred["label"], "is_ai": True, "confidence": conf}]
                    })
                elif prediction_mode == PREDICTION_DETECTION:
                    pred_list = adapter.predict_detection(img_path)

                    # 委托给 active_evaluator 进行边界框决策边界的高斯不确定度评分
                    uncertainty = evaluate_image_active_learning_score('detection', pred_list)

                    filtered = []
                    for det in pred_list:
                        if det.get("confidence", 0.0) >= req.confidence_threshold:
                            filtered.append({
                                "label": det["label"],
                                "box": det["box"],
                                "is_ai": True,
                                "confidence": float(det.get("confidence", 1.0))
                            })
                    batch_annotations.append({
                        "image_id": img_id,
                        "annotation_type": 'detection',
                        "annotations": filtered
                    })
                else:
                    raise ValueError(f"Unsupported pre-label prediction mode for task type: {req.task_type}")

                # 将主动学习评估得分即时入库
                db.update_image_uncertainty(img_id, uncertainty)

                processed_count += 1

                # 满一包或到达最后一张时，执行合并大事务保存
                if len(batch_annotations) >= batch_size or idx == len(unlabeled_images) - 1:
                    db.save_annotations_batch(batch_annotations)
                    batch_annotations.clear()

            except Exception as e:
                err_count += 1
                print(f"Error auto prelabeling image ID {img_id}: {e}")
                # 即使本张图预测或数据库写入单项出错，依然清空缓存中已处理合规的数据，防止漏提交
                if len(batch_annotations) > 0 and (len(batch_annotations) >= batch_size or idx == len(unlabeled_images) - 1):
                    db.save_annotations_batch(batch_annotations)
                    batch_annotations.clear()

        update_status_helper({
            "status": "completed",
            "processed_images": processed_count,
            "error_count": err_count,
            "message": f"Pseudo-labeling completed. Successfully processed: {processed_count}, Failed: {err_count}"
        })

    except Exception as e:
        update_status_helper({
            "status": "failed",
            "message": f"Pre-labeling aborted due to error: {str(e)}"
        })
    finally:
        try:
            lock.release()
        except Exception:
            pass
        if gpu_lock is not None:
            try:
                gpu_lock.release()
            except Exception:
                pass

def start_auto_prelabel_dispatcher(config: ConfigManager, db: DBManager, req: AutoPrelabelRequest, background_tasks) -> Dict[str, str]:
    """ API 接口分发器入口 """
    # 0.5 检查 API 凭证占位符，防御无效 API 调用导致的底层崩溃
    validation_error = validate_auto_prelabel_request(req)
    if validation_error:
        return {"status": "error", "message": f"Pre-labeling failed: {validation_error}"}

    if req.model_source == 'api':
        provider = req.api_provider or config.get("models.api.default_provider", "openai")
        api_key = config.get(f"models.api.{provider}.api_key", "")
        if not api_key or api_key.startswith("YOUR_"):
            return {
                "status": "error",
                "message": f"Pre-labeling failed: API key for provider '{provider}' is not configured or is a placeholder. Please configure it in API settings first."
            }

    from src.trainer.celery_app import read_training_status, write_prelabel_status, write_current_prelabel_task_id

    # 1. 检查当前是否在进行微调 (通过微调状态判定)
    status_info = read_training_status()
    if status_info.get("status") in {"training", "waiting"}:
        return {"status": "error", "message": "GPU is currently busy running a fine-tuning task. Please wait for it to complete."}

    # 额外通过物理锁校验进行防线加固，防止多进程下状态未刷新的同步盲区，同时对齐单测逻辑
    from src.config.file_lock import CrossPlatformFileLock
    gpu_lock_path = config.get("training.gpu_lock_file", "data/locks/finetune.lock")
    temp_gpu_lock = CrossPlatformFileLock(gpu_lock_path)
    if not temp_gpu_lock.acquire():
        return {"status": "error", "message": "GPU is currently busy running a fine-tuning task. Please wait for it to complete."}
    temp_gpu_lock.release()

    # 2. 检查是否已有预标注任务在运行
    prelabel_status = get_prelabel_status_dict()
    if prelabel_status.get("status") == "processing":
        return {"status": "error", "message": "Another auto pre-labeling task is already running. Please wait for it to complete."}

    task_id = str(uuid.uuid4())

    # 3. 决定使用 Celery 还是本地 BackgroundTasks
    from src.trainer.task_dispatcher import is_redis_available
    broker_url = config.get("celery.broker_url", "redis://127.0.0.1:6379/0")
    use_celery = is_redis_available(broker_url)

    # 初始化状态
    init_status = {
        "status": "processing",
        "total_images": 0,
        "processed_images": 0,
        "message": "Bulk pre-labeling task scheduled.",
        "error_count": 0,
        "task_id": task_id
    }
    write_current_prelabel_task_id(task_id)
    write_prelabel_status(init_status, task_id=task_id)

    if use_celery:
        try:
            from src.trainer.celery_app import run_celery_prelabel_task
            run_celery_prelabel_task.delay(
                model_source=req.model_source,
                task_type=req.task_type,
                model_path=req.model_path,
                backbone=req.backbone,
                api_provider=req.api_provider,
                confidence_threshold=req.confidence_threshold,
                task_id=task_id
            )
            return {"status": "success", "message": "Bulk pseudo-labeling task scheduled in Celery.", "task_id": task_id, "mode": "celery"}
        except Exception as e:
            print(f"Warning: Celery prelabel dispatch failed: {e}. Falling back to local background task...")

    # 本地降级运行
    def run_local_with_locks():
        gpu_lock_path = config.get("training.gpu_lock_file", "data/locks/finetune.lock")
        gpu_lock = CrossPlatformFileLock(gpu_lock_path)
        if not gpu_lock.acquire():
            write_prelabel_status({"status": "failed", "message": "GPU is busy."}, task_id=task_id)
            return
        prelabel_lock = get_prelabel_lock(config)
        if not prelabel_lock.acquire():
            gpu_lock.release()
            write_prelabel_status({"status": "failed", "message": "Pre-labeling task lock occupied."}, task_id=task_id)
            return
        try:
            run_auto_prelabel_task(config, db, req, prelabel_lock, gpu_lock, celery_task_id=task_id)
        finally:
            try:
                prelabel_lock.release()
            except Exception:
                pass
            try:
                gpu_lock.release()
            except Exception:
                pass

    background_tasks.add_task(run_local_with_locks)
    return {"status": "success", "message": "Bulk pseudo-labeling task scheduled in local thread.", "task_id": task_id, "mode": "local"}

def get_prelabel_status_dict() -> dict:
    """ 获取当前的伪标注执行进度与状态，引入看门狗检测机制 """
    from src.trainer.celery_app import read_prelabel_status, write_prelabel_status
    status_info = read_prelabel_status()

    if status_info.get("status") == "processing":
        last_active = status_info.get("last_active_time")
        runtime_config = get_runtime_config()
        timeout = float(runtime_config.get("training.task_watchdog_timeout_seconds", 45.0))
        if last_active and (time.time() - last_active) >= timeout:
            status_info = {
                "status": "failed",
                "message": "Detection watch-dog reset: bulk pre-labeling task crashed or timed out.",
                "total_images": 0,
                "processed_images": 0,
                "error_count": 0
            }
            write_prelabel_status(status_info)
            # 自动释放互斥物理锁
            try:
                get_prelabel_lock(runtime_config).release()
            except Exception:
                pass
            try:
                gpu_lock_path = runtime_config.get("training.gpu_lock_file", "data/locks/finetune.lock")
                CrossPlatformFileLock(gpu_lock_path).release()
            except Exception:
                pass
    return status_info
