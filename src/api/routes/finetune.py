import os
import time
import uuid
from fastapi import APIRouter, HTTPException, BackgroundTasks, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel
from typing import List, Dict, Any, Optional

from src.config.config_manager import ConfigManager
from src.db.db_manager import DBManager
from src.inference.api_adapter import APIModelAdapter
from src.inference.onnx_adapter import ONNXModelAdapter
from src.inference.pytorch_adapter import PyTorchModelAdapter
from src.trainer.fine_tuner import ClassificationFineTuner
from src.trainer.detection_tuner import DetectionFineTuner
from src.exporter.dataset_exporter import DatasetExporter
from src.config.file_lock import CrossPlatformFileLock
from src.trainer.celery_app import (
    read_training_status,
    write_current_training_task_id,
    read_current_training_task_id
)
from src.trainer.prelabel_dispatcher import (
    AutoPrelabelRequest,
    start_auto_prelabel_dispatcher,
    get_prelabel_status_dict
)

router = APIRouter()

# 定义微调任务全局互斥物理文件锁，防止多进程/多卡并发微调显存溢出 (OOM)
_training_lock = CrossPlatformFileLock("data/locks/finetune.lock")

# --- 请求数据模型（Pydantic 验证） ---
class PredictRequest(BaseModel):
    image_id: int
    model_source: str  # 'api', 'onnx', 'pytorch'
    task_type: str     # 'classification', 'detection'
    model_path: Optional[str] = None
    backbone: Optional[str] = None
    api_provider: Optional[str] = None

class FineTuneRequest(BaseModel):
    model_path: str       # 要微调的底座权重路径
    backbone: str         # 骨架网络名，例如 'resnet50'
    label_map: Dict[str, int] # 类别名称到整型ID的映射，例如: {"cat": 0, "dog": 1}
    task_type: Optional[str] = "classification" # classification, detection, segmentation
    augment: Optional[bool] = False             # 一键自适应数据增强开关
    augment_factor: Optional[int] = 5           # 数据增强扩增倍数
    device: Optional[str] = None                # 指定运行的硬件设备，例如 'cuda:0'，若为空则由配置文件定义

# --- 辅助方法 ---
def get_db(request: Request) -> DBManager:
    return request.app.state.db

def get_config(request: Request) -> ConfigManager:
    return request.app.state.config

def _verify_model_path_safe(model_path: str, config: ConfigManager) -> None:
    """
    安全校验：确保加载的模型路径位于指定的数据模型目录内，防路径穿越及任意敏感文件探测。
    """
    if not model_path:
        return
    model_dir = config.get("storage.model_dir", "data/models")
    
    abs_path = os.path.abspath(model_path)
    abs_model_dir = os.path.abspath(model_dir)
    
    prefix = abs_model_dir if abs_model_dir.endswith(os.sep) else abs_model_dir + os.sep
    if not abs_path.startswith(prefix) and abs_path != abs_model_dir:
        raise HTTPException(status_code=403, detail="Access denied. Model path is outside designated models directory.")

# --- 接口实现 ---

@router.post("/predict")
async def predict_prelabel(req: PredictRequest, request: Request):
    """
    AI 辅助预标注接口
    """
    config = get_config(request)
    db = get_db(request)
    
    # 路径安全沙箱校验，防路径穿越
    if req.model_path:
        _verify_model_path_safe(req.model_path, config)
        
    image_info = db.get_image_by_id(req.image_id)
    if not image_info:
        raise HTTPException(status_code=404, detail="Image not found")
        
    image_path = image_info["local_path"]
    
    try:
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
            
        if req.task_type == 'classification':
            pred = adapter.predict_classification(image_path)
            return {"task_type": "classification", "result": pred}
        elif req.task_type == 'detection':
            pred = adapter.predict_detection(image_path)
            return {"task_type": "detection", "results": pred}
        else:
            raise ValueError(f"Unknown task type: {req.task_type}")
            
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Prediction failed: {str(e)}")


@router.post("/finetune")
async def start_finetuning(req: FineTuneRequest, request: Request):
    """
    模型微调接口 (支持 Celery 分布式异步任务队列及本地守护线程降级调度)
    """
    config = get_config(request)
    db = get_db(request)
    
    # 路径安全沙箱校验，防路径穿越
    if req.model_path:
        _verify_model_path_safe(req.model_path, config)

    # 1. 检测当前是否已有训练在进行 (通过文件状态判定)
    status_info = read_training_status()
    if status_info.get("status") == "training":
        raise HTTPException(status_code=400, detail="Another fine-tuning task is already running or scheduled. Please wait for it to complete.")
        
    # 2. 瞬间加锁尝试，确保排他锁未被其他本地进程或预标注任务独占
    acquired = _training_lock.acquire()
    if not acquired:
        # 判断是否被预标注进程独占
        prelabel_status = get_prelabel_status_dict()
        if prelabel_status.get("status") == "processing":
            raise HTTPException(status_code=400, detail="GPU is currently busy running a bulk auto-labeling task. Please wait for it to complete.")
        raise HTTPException(status_code=400, detail="Another fine-tuning task is already running or scheduled. Please wait for it to complete.")
    _training_lock.release()
    
    # 生成唯一任务ID，实现状态隔离并跨进程持久化
    task_id = str(uuid.uuid4())
    write_current_training_task_id(task_id)
    
    # 3. 使用分发器派发任务
    from src.trainer.task_dispatcher import TrainingTaskDispatcher
    dispatcher = TrainingTaskDispatcher(config)
    mode = dispatcher.dispatch(db, req)
    
    return {"status": "success", "message": f"Fine-tuning task scheduled in backend (mode: {mode}).", "task_id": task_id}


@router.get("/finetune/status")
async def get_finetune_status(task_id: Optional[str] = None):
    """
    获取实时模型微调状态与进度指标
    """
    current_training_task_id = read_current_training_task_id()
    if task_id != current_training_task_id:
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
    return read_training_status()


@router.post("/auto-prelabel")
async def start_auto_prelabel(req: AutoPrelabelRequest, background_tasks: BackgroundTasks, request: Request):
    """
    启动批量伪标签自动标注任务 (后台异步执行)
    """
    config = get_config(request)
    db = get_db(request)
    res = start_auto_prelabel_dispatcher(config, db, req, background_tasks)
    if res["status"] == "error":
        raise HTTPException(status_code=400, detail=res["message"])
    return res


@router.get("/auto-prelabel/status")
async def get_auto_prelabel_status():
    """
    获取后台批量预标注任务的执行进度状态
    """
    return get_prelabel_status_dict()


@router.get("/export-dataset")
async def export_dataset(format: str, request: Request):
    """
    数据集一键打包导出接口，支持 COCO 或 YOLO 格式的 ZIP 压缩包下载
    """
    if format not in ["coco", "yolo"]:
        raise HTTPException(status_code=400, detail="Invalid export format. Must be 'coco' or 'yolo'.")
        
    config = get_config(request)
    db = get_db(request)
    
    try:
        exporter = DatasetExporter(config, db)
        if format == "coco":
            zip_path = exporter.export_coco()
            download_filename = "coco_dataset.zip"
        else:
            zip_path = exporter.export_yolo()
            download_filename = "yolo_dataset.zip"
            
        if not os.path.exists(zip_path):
            raise FileNotFoundError("Export zip file was not generated.")
            
        return FileResponse(
            zip_path, 
            media_type="application/zip", 
            filename=download_filename
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to export dataset: {str(e)}")


@router.get("/models")
async def list_models(request: Request):
    """
    列出所有本地的模型权重文件
    """
    config = get_config(request)
    model_dir = config.get("storage.model_dir", "data/models")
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


@router.post("/upload-model")
async def upload_model(request: Request):
    """
    上传权重文件至模型存储目录
    """
    from fastapi import UploadFile
    import shutil
    
    form = await request.form()
    file = form.get("file")
    if not file or not isinstance(file, UploadFile):
        raise HTTPException(status_code=400, detail="No model file provided.")
        
    config = get_config(request)
    model_dir = config.get("storage.model_dir", "data/models")
    os.makedirs(model_dir, exist_ok=True)
    
    ext = os.path.splitext(file.filename)[1].lower()
    allowed_exts = {'.onnx', '.pth', '.pt'}
    if ext not in allowed_exts:
        raise HTTPException(status_code=400, detail="Unsupported model format. Must be .onnx, .pth or .pt")
        
    save_path = os.path.join(model_dir, file.filename)
    try:
        with open(save_path, "wb") as buffer:
            shutil.copyfileobj(file.file, buffer)
        return {"status": "success", "model_path": save_path, "filename": file.filename}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Model upload failed: {str(e)}")


@router.get("/dataset/classes")
async def get_dataset_classes(task_type: str, request: Request):
    """
    获取数据集中针对某种任务类型的所有已标定类别列表
    """
    db = get_db(request)
    try:
        labels = db.get_all_labels(task_type)
        return {"status": "success", "classes": labels}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to query dataset classes: {str(e)}")
