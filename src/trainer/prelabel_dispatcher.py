import os
import threading
from typing import Dict, Any, List, Optional
from pydantic import BaseModel
from src.config.config_manager import ConfigManager
from src.db.db_manager import DBManager
from src.config.file_lock import CrossPlatformFileLock
from src.inference.api_adapter import APIModelAdapter
from src.inference.onnx_adapter import ONNXModelAdapter
from src.inference.pytorch_adapter import PyTorchModelAdapter

# Pydantic 校验模型，移至此解耦，方便 API 层直接导入
class AutoPrelabelRequest(BaseModel):
    model_source: str
    task_type: str
    model_path: Optional[str] = None
    backbone: Optional[str] = None
    api_provider: Optional[str] = None
    confidence_threshold: Optional[float] = 0.25  # 伪标签筛选置信度阈值

_auto_prelabel_lock = CrossPlatformFileLock("data/locks/prelabel.lock")
_auto_prelabel_status = {
    "status": "idle",
    "total_images": 0,
    "processed_images": 0,
    "message": "System is idle.",
    "error_count": 0
}

def run_auto_prelabel_task(config: ConfigManager, db: DBManager, req: AutoPrelabelRequest, lock: CrossPlatformFileLock, gpu_lock: Optional[CrossPlatformFileLock] = None):
    global _auto_prelabel_status
    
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
        _auto_prelabel_status.update({
            "status": "completed",
            "message": "No unlabeled images found. Auto pre-labeling completed immediately.",
            "total_images": 0,
            "processed_images": 0
        })
        lock.release()
        if gpu_lock is not None:
            gpu_lock.release()
        return
        
    _auto_prelabel_status.update({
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
        
        import time
        for idx, img_info in enumerate(unlabeled_images):
            img_id = img_info["id"]
            img_path = img_info["local_path"]
            
            # API 速率自适应保护限速器：在连续处理大模型 API 请求时，进行防 TPM/RPM 撞墙的自适应延迟睡眠
            if idx > 0 and req.model_source == 'api':
                rate_limit_delay = float(config.get("models.api.rate_limit.request_delay_seconds", 0.8))
                time.sleep(rate_limit_delay)
                
            _auto_prelabel_status.update({
                "status": "processing",
                "processed_images": processed_count,
                "error_count": err_count,
                "message": f"Processing image {idx+1}/{len(unlabeled_images)}: {img_info['filename']}",
                "last_active_time": time.time()
            })
            
            try:
                import math
                uncertainty = 0.0
                
                if req.task_type == 'classification':
                    pred = adapter.predict_classification(img_path)
                    conf = pred.get("confidence", 0.0)
                    # 临界置信度高斯不确定性测度 (在 0.5 左右取得最大值 1.0)
                    uncertainty = math.exp(-((conf - 0.5) ** 2) / (2 * 0.15 ** 2))
                    
                    batch_annotations.append({
                        "image_id": img_id,
                        "annotation_type": 'classification',
                        "annotations": [{"label": pred["label"], "is_ai": True, "confidence": conf}]
                    })
                elif req.task_type == 'detection':
                    pred_list = adapter.predict_detection(img_path)
                    if pred_list:
                        # 寻找最逼近决策边界 0.5 临界值的框置信度，评估不确定度边界值
                        closest_conf = min([det.get("confidence", 0.0) for det in pred_list], key=lambda c: abs(c - 0.5))
                        uncertainty = math.exp(-((closest_conf - 0.5) ** 2) / (2 * 0.15 ** 2))
                    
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
                
        _auto_prelabel_status.update({
            "status": "completed",
            "processed_images": processed_count,
            "error_count": err_count,
            "message": f"Pseudo-labeling completed. Successfully processed: {processed_count}, Failed: {err_count}"
        })
        
    except Exception as e:
        _auto_prelabel_status.update({
            "status": "failed",
            "message": f"Pre-labeling aborted due to error: {str(e)}"
        })
    finally:
        lock.release()
        if gpu_lock is not None:
            gpu_lock.release()

def start_auto_prelabel_dispatcher(config: ConfigManager, db: DBManager, req: AutoPrelabelRequest, background_tasks) -> Dict[str, str]:
    """ API 接口分发器入口 """
    # 1. 检查当前是否在进行微调 (通过微调状态判定)
    from src.trainer.celery_app import read_training_status
    status_info = read_training_status()
    if status_info.get("status") == "training":
        return {"status": "error", "message": "GPU is currently busy running a fine-tuning task. Please wait for it to complete."}
        
    # 2. 尝试抢占 GPU 微调文件锁，保证独占硬件
    gpu_lock_path = config.get("training.gpu_lock_file", "data/locks/finetune.lock")
    gpu_lock = CrossPlatformFileLock(gpu_lock_path)
    if not gpu_lock.acquire():
        return {"status": "error", "message": "GPU is currently busy running a fine-tuning task. Please wait for it to complete."}
        
    # 3. 抢占预标注任务本锁
    acquired = _auto_prelabel_lock.acquire()
    if not acquired:
        gpu_lock.release()
        return {"status": "error", "message": "Another auto pre-labeling task is already running. Please wait for it to complete."}
        
    background_tasks.add_task(run_auto_prelabel_task, config, db, req, _auto_prelabel_lock, gpu_lock)
    return {"status": "success", "message": "Bulk pseudo-labeling task scheduled in background."}

def get_prelabel_status_dict() -> dict:
    """ 获取当前的伪标注执行进度与状态，引入看门狗检测机制 """
    global _auto_prelabel_status
    if _auto_prelabel_status.get("status") == "processing":
        last_active = _auto_prelabel_status.get("last_active_time")
        if last_active and (time.time() - last_active) >= 45.0:
            _auto_prelabel_status.update({
                "status": "failed",
                "message": "Detection watch-dog reset: bulk pre-labeling task crashed or timed out."
            })
            # 自动释放互斥物理锁
            try:
                _auto_prelabel_lock.release()
            except Exception:
                pass
            try:
                from src.config.config_manager import ConfigManager
                gpu_lock_path = ConfigManager().get("training.gpu_lock_file", "data/locks/finetune.lock")
                from src.config.file_lock import CrossPlatformFileLock
                CrossPlatformFileLock(gpu_lock_path).release()
            except Exception:
                pass
    return _auto_prelabel_status
