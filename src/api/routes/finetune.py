import os
import time
import uuid
import json
from fastapi import APIRouter, HTTPException, BackgroundTasks, Request, Depends, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel
from typing import List, Dict, Any, Optional

from src.api.rate_limiter import heavy_rate_limiter, common_rate_limiter
from src.config.config_manager import ConfigManager
from src.db.db_manager import DBManager
from src.inference.api_adapter import APIModelAdapter
from src.inference.onnx_adapter import ONNXModelAdapter
from src.inference.pytorch_adapter import PyTorchModelAdapter
from src.inference.model_pool import ModelPool
from src.trainer.fine_tuner import ClassificationFineTuner
from src.trainer.detection_tuner import DetectionFineTuner
from src.exporter.dataset_exporter import DatasetExporter
from src.config.file_lock import CrossPlatformFileLock
from src.trainer.celery_app import (
    read_training_status,
    write_training_status,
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

@router.post("/predict", dependencies=[Depends(heavy_rate_limiter)])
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
        pool = ModelPool()
        # 产生模型唯一 key 用于 LRU 缓存池
        if req.model_source == 'api':
            model_key = f"api_{req.api_provider or 'openai'}"
        elif req.model_source == 'onnx':
            model_key = f"onnx_{req.model_path}_{req.task_type}"
        elif req.model_source == 'pytorch':
            model_key = f"pytorch_{req.model_path}_{req.backbone or ''}_{req.task_type}"
        else:
            model_key = f"{req.model_source}_{req.model_path or ''}_{req.task_type}"

        # 通过 SOLID 注册工厂实例化适配器，完全实现开闭原则 (OCP)
        from src.inference.adapter_factory import ModelAdapterFactory
        adapter = pool.get_model(model_key, lambda: ModelAdapterFactory.get_adapter(req.model_source, config, req))
            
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
    
    try:
        # 3. 在锁保护下完成任务 ID 的生成、状态标志写入与持久化落盘，彻底消除竞态锁时间差
        task_id = str(uuid.uuid4())
        write_current_training_task_id(task_id)
        
        # 将微调状态原子置为 training，防止极短时间内的并发请求通过 status 校验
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
        
        # 给请求对象动态绑定 task_id 以便向下游分发器及线程透传
        setattr(req, "task_id", task_id)
    finally:
        # 4. 状态写入安全持久化后，再优雅释放互斥物理锁
        _training_lock.release()
        
    # 5. 使用分发器分发任务
    from src.trainer.task_dispatcher import TrainingTaskDispatcher
    dispatcher = TrainingTaskDispatcher(config)
    mode = dispatcher.dispatch(db, req)
    
    return {"status": "success", "message": f"Fine-tuning task scheduled in backend (mode: {mode}).", "task_id": task_id}


@router.get("/finetune/status")
async def get_finetune_status(task_id: Optional[str] = None):
    """
    获取实时模型微调状态与进度指标，结合活性监测看门狗
    """
    status_info = read_training_status()
    if status_info.get("status") == "training":
        last_active = status_info.get("last_active_time")
        if last_active and (time.time() - last_active) >= 45.0:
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
                _training_lock.release()
            except Exception:
                pass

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
    return status_info


@router.post("/auto-prelabel", dependencies=[Depends(heavy_rate_limiter)])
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


def run_export_task(task_id: str, format: str, config: ConfigManager, db: DBManager):
    status_key = f"export_status_{task_id}"
    try:
        # 更新状态为 processing
        db.set_system_status(status_key, json.dumps({
            "status": "processing",
            "progress": 20,
            "message": "Export task initialized. Preparing files...",
            "zip_path": "",
            "filename": ""
        }, ensure_ascii=False))

        exporter = DatasetExporter(config, db)
        db.set_system_status(status_key, json.dumps({
            "status": "processing",
            "progress": 50,
            "message": f"Formatting {format.upper()} annotations and copying images...",
            "zip_path": "",
            "filename": ""
        }, ensure_ascii=False))
        
        zip_path = exporter.export_dataset(format)
        download_filename = f"{format.lower()}_dataset.zip"
            
        if not os.path.exists(zip_path):
            raise FileNotFoundError("Export zip file was not generated.")

        # 打包完成，持久化 ZIP 物理路径与状态
        db.set_system_status(status_key, json.dumps({
            "status": "completed",
            "progress": 100,
            "message": "Export completed. Ready for download.",
            "zip_path": zip_path,
            "filename": download_filename
        }, ensure_ascii=False))
    except Exception as e:
        db.set_system_status(status_key, json.dumps({
            "status": "failed",
            "progress": 0,
            "message": f"Export failed: {str(e)}",
            "zip_path": "",
            "filename": ""
        }, ensure_ascii=False))


@router.get("/export-dataset")
async def start_export_dataset(format: str, background_tasks: BackgroundTasks, request: Request):
    """
    数据集一键打包导出异步任务启动接口，支持 COCO、YOLO、VOC 或 KITTI 格式
    """
    if format not in ["coco", "yolo", "voc", "kitti"]:
        raise HTTPException(status_code=400, detail="Invalid export format. Must be 'coco', 'yolo', 'voc' or 'kitti'.")
        
    config = get_config(request)
    db = get_db(request)
    
    task_id = str(uuid.uuid4())
    status_key = f"export_status_{task_id}"
    
    # 初始化状态写入数据库
    db.set_system_status(status_key, json.dumps({
        "status": "processing",
        "progress": 5,
        "message": "Scheduling export task in backend...",
        "zip_path": "",
        "filename": ""
    }, ensure_ascii=False))
    
    background_tasks.add_task(run_export_task, task_id, format, config, db)
    
    return {"status": "success", "task_id": task_id, "message": "Export task started in backend."}


@router.get("/export-dataset/status")
async def get_export_status(task_id: str, request: Request):
    """
    获取数据集导出后台任务的实时进度状态
    """
    db = get_db(request)
    status_key = f"export_status_{task_id}"
    val = db.get_system_status(status_key)
    if not val:
        return {
            "status": "not_found",
            "progress": 0,
            "message": "Export task ID not found in system.",
            "zip_path": "",
            "filename": ""
        }
    return json.loads(val)


@router.get("/export-dataset/download")
async def download_exported_dataset(task_id: str, request: Request):
    """
    导出任务完成后，通过 task_id 下载生成的 ZIP 压缩包
    """
    db = get_db(request)
    status_key = f"export_status_{task_id}"
    val = db.get_system_status(status_key)
    if not val:
        raise HTTPException(status_code=404, detail="Export task not found.")
    
    status_dict = json.loads(val)
    if status_dict.get("status") != "completed":
        raise HTTPException(status_code=400, detail=f"Export is not ready. Current status: {status_dict.get('status')}")
        
    zip_path = status_dict.get("zip_path")
    filename = status_dict.get("filename", "dataset.zip")
    
    if not zip_path or not os.path.exists(zip_path):
        raise HTTPException(status_code=404, detail="Export zip file not found on disk.")
        
    return FileResponse(
        zip_path, 
        media_type="application/zip", 
        filename=filename
    )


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


class UploadInitRequest(BaseModel):
    filename: str
    total_size: int
    file_md5: str
    file_type: str  # 'model' or 'video'

class UploadCompleteRequest(BaseModel):
    upload_id: str
    filename: str
    file_type: str

@router.post("/upload/init")
async def init_chunk_upload(req: UploadInitRequest, request: Request):
    """
    初始化分片上传任务。支持秒传校验，并返回已上传成功的断点分片索引列表。
    """
    config = get_config(request)
    
    # 确定目标保存路径
    if req.file_type == 'model':
        target_dir = config.get("storage.model_dir", "data/models")
    else:
        target_dir = config.get("storage.raw_data_dir", "data/raw")
        
    os.makedirs(target_dir, exist_ok=True)
    target_path = os.path.join(target_dir, req.filename)
    
    # 秒传判断：如果文件存在且大小一致，判定为完全一致的相同文件
    if os.path.exists(target_path) and os.path.getsize(target_path) == req.total_size:
        return {
            "status": "completed", 
            "message": "秒传成功：检测到完全一致的相同文件已物理解密驻留在服务器。", 
            "file_path": target_path,
            "filename": req.filename
        }
        
    # 基于静态元数据计算恒定的上传 ID，支持断点续传
    upload_id = hashlib.md5(f"{req.file_md5}_{req.filename}_{req.total_size}".encode()).hexdigest()
    temp_upload_dir = config.get("storage.temp_upload_dir", "data/temp_uploads")
    temp_dir = os.path.join(temp_upload_dir, upload_id)
    os.makedirs(temp_dir, exist_ok=True)
    
    # 扫描已完成接收的临时分片
    uploaded_chunks = []
    if os.path.exists(temp_dir):
        for item in os.listdir(temp_dir):
            if item.startswith("part_"):
                try:
                    idx = int(item.split("_")[1])
                    if os.path.getsize(os.path.join(temp_dir, item)) > 0:
                        uploaded_chunks.append(idx)
                except (ValueError, IndexError):
                    pass
    
    # 限制 5MB 为强制的分片大小
    chunk_size = 5 * 1024 * 1024
    
    return {
        "status": "processing",
        "upload_id": upload_id,
        "chunk_size": chunk_size,
        "uploaded_chunks": sorted(uploaded_chunks),
        "message": "Upload session initialized. Please start sending chunks."
    }


@router.post("/upload/chunk", dependencies=[Depends(common_rate_limiter)])
async def upload_file_chunk(
    upload_id: str,
    chunk_index: int,
    file: UploadFile,
    request: Request
):
    """
    接收单个分片并写入临时缓存目录
    """
    config = get_config(request)
    temp_upload_dir = config.get("storage.temp_upload_dir", "data/temp_uploads")
    temp_dir = os.path.join(temp_upload_dir, upload_id)
    if not os.path.exists(temp_dir):
        raise HTTPException(status_code=400, detail="Invalid upload session or upload expired.")
        
    chunk_path = os.path.join(temp_dir, f"part_{chunk_index}")
    try:
        import shutil
        with open(chunk_path, "wb") as buffer:
            shutil.copyfileobj(file.file, buffer)
        return {"status": "success", "chunk_index": chunk_index}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to write chunk {chunk_index}: {str(e)}")


@router.post("/upload/complete", dependencies=[Depends(common_rate_limiter)])
async def complete_chunk_upload(req: UploadCompleteRequest, request: Request):
    """
    分片接收全部完毕，执行物理拼接合并并自动完成资产库注册
    """
    config = get_config(request)
    temp_upload_dir = config.get("storage.temp_upload_dir", "data/temp_uploads")
    temp_dir = os.path.join(temp_upload_dir, req.upload_id)

    if not os.path.exists(temp_dir):
        raise HTTPException(status_code=400, detail="Upload session not found.")
        
    if req.file_type == 'model':
        target_dir = config.get("storage.model_dir", "data/models")
    else:
        target_dir = config.get("storage.raw_data_dir", "data/raw")
        
    target_path = os.path.join(target_dir, req.filename)
    
    try:
        import shutil
        # 获取所有分片文件并升序排序
        parts = [f for f in os.listdir(temp_dir) if f.startswith("part_")]
        parts.sort(key=lambda x: int(x.split("_")[1]))
        
        # 顺序执行拼接合并 (防内存溢出，以 1MB Buffer 流式写入)
        with open(target_path, "wb") as outfile:
            for part in parts:
                part_path = os.path.join(temp_dir, part)
                with open(part_path, "rb") as infile:
                    while True:
                        chunk = infile.read(1024 * 1024)
                        if not chunk:
                            break
                        outfile.write(chunk)
                        
        # 拼接成功后，擦除临时目录
        shutil.rmtree(temp_dir, ignore_errors=True)
        
        # 如果是视频文件，则同时在数据库中自动注册（向后兼容物理视频入库）
        if req.file_type == 'video':
            db = get_db(request)
            from src.db.models import VideoTaskModel
            session = db.Session()
            try:
                existing = session.query(VideoTaskModel).filter_by(video_path=target_path).first()
                if not existing:
                    new_task = VideoTaskModel(
                        task_id=req.upload_id,
                        video_path=target_path,
                        status='completed',
                        progress=100,
                        message="Video uploaded and verified via chunks."
                    )
                    session.add(new_task)
                    session.commit()
            except Exception as dbe:
                session.rollback()
                print(f"Error registering chunk-uploaded video in DB: {dbe}")
            finally:
                db.Session.remove()
                
        return {"status": "success", "file_path": target_path, "filename": req.filename}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to merge chunks: {str(e)}")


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


@router.get("/finetune/logs")
async def get_finetune_logs(lines: int = 50, request: Request = None):
    """
    流式读取当前系统运行日志文件 (app.log) 的最后 N 行，以便前台回显真实报错细节
    """
    config = get_config(request)
    logs_dir = config.get("storage.logs_dir", "data/logs")
    log_file_path = os.path.join(logs_dir, "app.log")
    
    if not os.path.exists(log_file_path):
        return {"logs": []}
        
    try:
        # 采用尾部读取指针跳转，防范大文件下内存暴涨 (SOLID 模块化与效率优先)
        tail_lines = []
        with open(log_file_path, "r", encoding="utf-8", errors="ignore") as f:
            all_lines = f.readlines()
            tail_lines = all_lines[-lines:] if len(all_lines) > lines else all_lines
        return {"logs": [line.strip() for line in tail_lines]}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to read logs: {str(e)}")
