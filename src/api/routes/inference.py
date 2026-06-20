from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from pydantic import BaseModel

from src.api.dependencies import get_config, get_db
from src.api.rate_limiter import heavy_rate_limiter
from src.config.annotation_tasks import (
    PREDICTION_CLASSIFICATION,
    PREDICTION_DETECTION,
    get_prelabel_prediction_mode,
)
from src.inference.model_asset_service import ModelAssetService
from src.inference.model_pool import ModelPool
from src.inference.prelabel_dispatcher import (
    AutoPrelabelRequest,
    get_prelabel_status_dict,
    start_auto_prelabel_dispatcher,
)


router = APIRouter()


class PredictRequest(BaseModel):
    image_id: int
    model_source: str
    task_type: str
    model_path: Optional[str] = None
    backbone: Optional[str] = None
    api_provider: Optional[str] = None


@router.post("/predict", dependencies=[Depends(heavy_rate_limiter)])
async def predict_prelabel(req: PredictRequest, request: Request):
    """使用已配置的模型资产为单张图片生成辅助标注。"""
    config = get_config(request)
    db = get_db(request)

    if req.model_path:
        ModelAssetService(config).verify_model_path_safe(req.model_path)

    image_info = db.get_image_by_id(req.image_id)
    if not image_info:
        raise HTTPException(status_code=404, detail="Image not found")

    try:
        if req.model_source == "api":
            model_key = f"api_{req.api_provider or 'openai'}"
        elif req.model_source == "onnx":
            model_key = f"onnx_{req.model_path}_{req.task_type}"
        elif req.model_source == "pytorch":
            model_key = f"pytorch_{req.model_path}_{req.backbone or ''}_{req.task_type}"
        else:
            model_key = f"{req.model_source}_{req.model_path or ''}_{req.task_type}"

        from src.inference.adapter_factory import ModelAdapterFactory

        adapter = ModelPool().get_model(
            model_key,
            lambda: ModelAdapterFactory.get_adapter(req.model_source, config, req),
        )
        prediction_mode = get_prelabel_prediction_mode(req.task_type)
        image_path = image_info["local_path"]

        if prediction_mode == PREDICTION_CLASSIFICATION:
            return {
                "task_type": PREDICTION_CLASSIFICATION,
                "result": adapter.predict_classification(image_path),
            }
        if prediction_mode == PREDICTION_DETECTION:
            return {
                "task_type": PREDICTION_DETECTION,
                "results": adapter.predict_detection(image_path),
            }
        raise ValueError(f"Unknown or unsupported prediction task type: {req.task_type}")
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Prediction failed: {exc}") from exc


@router.post("/auto-prelabel", dependencies=[Depends(heavy_rate_limiter)])
async def start_auto_prelabel(
    req: AutoPrelabelRequest,
    background_tasks: BackgroundTasks,
    request: Request,
):
    """启动批量辅助标注任务。"""
    result = start_auto_prelabel_dispatcher(
        get_config(request),
        get_db(request),
        req,
        background_tasks,
    )
    if result["status"] == "error":
        raise HTTPException(status_code=400, detail=result["message"])
    return result


@router.get("/auto-prelabel/status")
async def get_auto_prelabel_status():
    """返回批量辅助标注任务状态。"""
    return get_prelabel_status_dict()


@router.get("/models")
async def list_models(request: Request):
    """列出可用于预标注和质量检查的本地模型资产。"""
    return ModelAssetService(get_config(request)).get_model_list()
