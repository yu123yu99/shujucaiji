import os
import time
import uuid
import json
import asyncio
from types import SimpleNamespace
from fastapi import APIRouter, HTTPException, BackgroundTasks, Request, Depends, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from pydantic import BaseModel
from typing import List, Dict, Any, Optional

from src.api.dependencies import get_config, get_db
from src.api.rate_limiter import heavy_rate_limiter, common_rate_limiter
from src.security.auth import require_admin_access
from src.security.auth import authorize_websocket
from src.runtime.dependencies import get_runtime_config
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
from src.config.annotation_tasks import (
    PREDICTION_CLASSIFICATION,
    PREDICTION_DETECTION,
    get_prelabel_prediction_mode,
)
from src.config.model_roles import resolve_finetune_model_defaults
from src.trainer.dataset_readiness import DatasetReadinessService

router = APIRouter()
websocket_router = APIRouter()

from src.trainer.finetune_service import FinetuneService


def get_websocket_config(websocket: WebSocket):
    app = getattr(websocket, "app", None)
    state = getattr(app, "state", None)
    config = getattr(state, "config", None)
    return config if config is not None else get_runtime_config()

# --- 请求数据模型（Pydantic 验证） ---
class PredictRequest(BaseModel):
    image_id: int
    model_source: str  # 'api', 'onnx', 'pytorch'
    task_type: str
    model_path: Optional[str] = None
    backbone: Optional[str] = None
    api_provider: Optional[str] = None

class FineTuneRequest(BaseModel):
    model_path: Optional[str] = None       # 要微调的底座权重路径
    backbone: Optional[str] = None         # 骨架网络名，例如 'resnet50'
    label_map: Dict[str, int]
    task_type: Optional[str] = "classification" # classification, detection, segmentation
    augment: Optional[bool] = False             # 一键自适应数据增强开关
    augment_factor: Optional[int] = 5           # 数据增强扩增倍数
    device: Optional[str] = None                # 指定运行的硬件设备，例如 'cuda:0'，若为空则由配置文件定义

# --- 接口实现 ---

class FineTuneReadinessRequest(BaseModel):
    label_map: Dict[str, int]
    task_type: Optional[str] = "classification"


@router.post("/predict", dependencies=[Depends(heavy_rate_limiter)])
async def predict_prelabel(req: PredictRequest, request: Request):
    """
    AI 辅助预标注接口
    """
    config = get_config(request)
    db = get_db(request)

    # 路径安全沙箱校验，防路径穿越
    if req.model_path:
        FinetuneService(config).verify_model_path_safe(req.model_path)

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

        prediction_mode = get_prelabel_prediction_mode(req.task_type)
        if prediction_mode == PREDICTION_CLASSIFICATION:
            pred = adapter.predict_classification(image_path)
            return {"task_type": "classification", "result": pred}
        elif prediction_mode == PREDICTION_DETECTION:
            pred = adapter.predict_detection(image_path)
            return {"task_type": "detection", "results": pred}
        else:
            raise ValueError(f"Unknown or unsupported prediction task type: {req.task_type}")

    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Prediction failed: {str(e)}")


@router.post("/finetune/readiness")
async def get_finetune_readiness(req: FineTuneReadinessRequest, request: Request):
    config = get_config(request)
    db = get_db(request)
    return DatasetReadinessService(config).evaluate(
        db,
        req.task_type or "classification",
        req.label_map,
    )


@router.post("/finetune")
async def start_finetuning(req: FineTuneRequest, request: Request):
    """
    模型微调接口 (支持 Celery 分布式异步任务队列及本地守护线程降级调度)
    """
    config = get_config(request)
    db = get_db(request)
    readiness = DatasetReadinessService(config).evaluate(
        db,
        req.task_type or "classification",
        req.label_map,
    )
    if not readiness["ready"]:
        raise HTTPException(
            status_code=400,
            detail={
                "message": "训练数据尚未就绪",
                "readiness": readiness,
            },
        )

    try:
        model_path, backbone = resolve_finetune_model_defaults(
            config,
            req.task_type or "classification",
            req.model_path,
            req.backbone,
        )
    except ValueError as exc:
        raise HTTPException(status_code=500, detail=str(exc))

    request_updates = {"model_path": model_path, "backbone": backbone}
    if hasattr(req, "model_copy"):
        resolved_req = req.model_copy(update=request_updates)
    else:
        resolved_req = req.copy(update=request_updates)

    # 使用服务层安全启动微调并生成 task_id
    service = FinetuneService(config)
    task_id = service.try_start_finetune_task(resolved_req, db)

    # Pydantic 模型不允许动态写入额外字段；使用运行时 payload 向下游透传 task_id。
    if hasattr(resolved_req, "model_dump"):
        task_payload = resolved_req.model_dump()
    else:
        task_payload = resolved_req.dict()
    task_req = SimpleNamespace(**task_payload, task_id=task_id)

    # 使用分发器分发任务
    from src.trainer.task_dispatcher import TrainingTaskDispatcher
    dispatcher = TrainingTaskDispatcher(config)
    mode = dispatcher.dispatch(db, task_req)

    return {"status": "success", "message": f"Fine-tuning task scheduled in backend (mode: {mode}).", "task_id": task_id}


@router.get("/finetune/status")
async def get_finetune_status(request: Request, task_id: Optional[str] = None):
    """
    获取实时模型微调状态与进度指标，结合活性监测看门狗
    """
    service = FinetuneService(get_config(request))
    status_info = service.check_and_reset_stale_task()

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


@websocket_router.websocket("/finetune/status/ws")
async def websocket_finetune_status(websocket: WebSocket):
    config = get_websocket_config(websocket)
    accepted_protocol = authorize_websocket(websocket, config)
    if accepted_protocol:
        await websocket.accept(subprotocol=accepted_protocol)
    else:
        await websocket.accept()
    print("[WebSocket] Client connected to fine-tuning status stream")
    service = FinetuneService(config)
    try:
        while True:
            status_info = service.check_and_reset_stale_task()

            # 追加运行时硬件配给与动态显卡信息，杜绝硬编码
            has_cuda = False
            gpu_name = "CPU Standard"
            try:
                import torch
                has_cuda = torch.cuda.is_available()
                if has_cuda:
                    gpu_name = torch.cuda.get_device_name(0)
            except ImportError:
                pass

            status_info["gpu_available"] = has_cuda
            status_info["gpu_name"] = gpu_name
            status_info["active_device"] = status_info.get("device", "cpu")

            await websocket.send_json(status_info)
            await asyncio.sleep(1.0)
    except WebSocketDisconnect:
        print("[WebSocket] Client disconnected from fine-tuning status stream")
    except Exception as e:
        print(f"[WebSocket] Error in status stream: {e}")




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





@router.get("/models")
async def list_models(request: Request):
    """
    列出所有本地的模型权重文件
    """
    config = get_config(request)
    service = FinetuneService(config)
    return service.get_model_list()





@router.get("/finetune/logs", dependencies=[Depends(require_admin_access)])
async def get_finetune_logs(lines: int = 50, request: Request = None):
    """
    流式读取当前系统运行日志文件 (app.log) 的最后 N 行，以便前台回显真实报错细节
    """
    config = get_config(request)
    service = FinetuneService(config)
    logs = service.read_tail_logs(lines)
    return {"logs": logs}

class ModelHotSwapRequest(BaseModel):
    model_key: str
    adapter_name: str
    adapter_path: str

@router.post(
    "/models/hot-swap",
    dependencies=[Depends(heavy_rate_limiter), Depends(require_admin_access)],
)
async def hot_swap_lora_adapter(req: ModelHotSwapRequest, request: Request):
    """
    LoRA 模型与高效分类头增量权重的云端热插拔挂载网关。
    在不重启 Uvicorn 进程、不重载大模型主干的情况下，瞬间秒级在线热插拔和切换适配器。
    """
    config = get_config(request)
    service = FinetuneService(config)
    msg = service.hot_swap_lora_adapter(req.model_key, req.adapter_name, req.adapter_path)
    return {"status": "success", "message": msg}

class ModelQuantizeRequest(BaseModel):
    model_path: str
    task_type: str = "detection" # detection, classification
    test_image_ids: List[int] = [] # 用于评估精度降级的测试图片ID列表

@router.post("/models/quantize", dependencies=[Depends(require_admin_access)])
async def quantize_model_endpoint(req: ModelQuantizeRequest, request: Request):
    """
    一键将指定 ONNX 模型动态量化为 INT8 精简模型，并返回体积压缩率与精度跌落报告
    """
    config = get_config(request)
    db = get_db(request)

    FinetuneService(config).verify_model_path_safe(req.model_path)

    base_dir, filename = os.path.split(req.model_path)
    name_part, ext = os.path.splitext(filename)
    output_suffix = config.get("quantization.output_suffix", "_quant_int8")
    quant_filename = f"{name_part}{output_suffix}{ext}"
    quant_path = os.path.join(base_dir, quant_filename)

    # 1. 执行动态量化
    from src.trainer.quantizer import ONNXModelQuantizer
    quantizer = ONNXModelQuantizer(config)
    res = quantizer.quantize_dynamic(req.model_path, quant_path)

    if res.get("status") == "error":
        raise HTTPException(status_code=500, detail=f"Quantization failed: {res.get('message')}")

    # 2. 如果提供了测试样本或库中存在样本，进行一键精度降级与吞吐率提升评估
    evaluation_report = None
    max_eval_images = int(config.get("quantization.max_eval_images", 10))

    test_images = []
    if req.test_image_ids:
        for img_id in req.test_image_ids[:max_eval_images]:
            img_info = db.get_image_by_id(img_id)
            if img_info and os.path.exists(img_info["local_path"]):
                test_images.append(img_info["local_path"])
    else:
        from src.db.models import ImageModel
        session = db.Session()
        try:
            # 优先选择已标注的样本
            rows = session.query(ImageModel).filter(ImageModel.status == "labeled").limit(max_eval_images).all()
            if not rows:
                # 兜底选择任何已上传的样本
                rows = session.query(ImageModel).limit(max_eval_images).all()
            test_images = [r.local_path for r in rows if r.local_path and os.path.exists(r.local_path)]
        except Exception as db_ex:
            print(f"Warning: Failed to retrieve automatic evaluation images: {db_ex}")
        finally:
            db.Session.remove()

    if test_images:
        try:
            from src.inference.onnx_adapter import ONNXModelAdapter
            # 分别装载 FP32 原模型与 INT8 量化模型
            orig_adapter = ONNXModelAdapter(config, req.model_path, model_type=req.task_type)
            quant_adapter = ONNXModelAdapter(config, quant_path, model_type=req.task_type)

            evaluation_report = quantizer.evaluate_quantization_decay(
                orig_adapter, quant_adapter, test_images
            )
        except Exception as eval_ex:
            print(f"Warning: Evaluation failed during quantization: {eval_ex}")

    return {
        "status": "success",
        "quantization_info": res,
        "evaluation_report": evaluation_report
    }

@router.get("/finetune/runs")
async def get_all_finetune_runs(request: Request):
    """
    获取系统中所有历史 Fine-tuning 训练 Runs 列表 (从 system_status 提取)
    """
    db = get_db(request)
    runs = []
    try:
        from sqlalchemy import text
        # 查询以 finetune_run: 开头的所有状态记录
        with db.engine.connect() as conn:
            res = conn.execute(text("SELECT key, value FROM system_status WHERE key LIKE 'finetune_run:%'"))
            for row in res:
                val_str = getattr(row, "value", row[1] if len(row) > 1 else None)
                if val_str:
                    try:
                        run_info = json.loads(val_str)
                        runs.append(run_info)
                    except Exception:
                        pass
        # 按完成时间倒序
        runs.sort(key=lambda x: x.get("completed_at", ""), reverse=True)
    except Exception as e:
        print(f"Warning: Failed to fetch finetune runs: {e}")
    return runs

@router.get("/finetune/runs/{task_id}")
async def get_finetune_run_detail(task_id: str, request: Request):
    """
    根据 task_id 获取特定 Fine-tuning 训练 Run 的详细指标历史
    """
    db = get_db(request)
    val = db.get_system_status(f"finetune_run:{task_id}")
    if not val:
        raise HTTPException(status_code=404, detail="Finetune run not found.")
    try:
        return json.loads(val)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to parse run data: {str(e)}")
