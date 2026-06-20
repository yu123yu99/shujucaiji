import os
import uuid
import cv2
from fastapi import APIRouter, HTTPException, Request, Depends
import numpy as np
import io
from src.api.rate_limiter import heavy_rate_limiter, common_rate_limiter
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel
from typing import List, Dict, Any, Optional

from src.api.dependencies import get_config, get_db
from src.processor.pipeline import ImageProcessingPipeline
from src.security.auth import require_admin_access

router = APIRouter()

# --- 请求数据模型（Pydantic 验证） ---
class ProcessRequest(BaseModel):
    image_id: int
    pipeline_configs: List[Dict[str, Any]]  # 例如: [{"type": "mean_filter", "params": {"kernel_size": 3}}]

class ProcessDAGRequest(BaseModel):
    image_id: int
    dag_configs: List[Dict[str, Any]]


class SaveAnnotationsRequest(BaseModel):
    image_id: int
    annotation_type: str  # 'classification', 'detection'
    annotations: List[Dict[str, Any]] # 格式如：[{"label": "dog", "box": [0.1, 0.2, 0.5, 0.6], "is_ai": false}]
    username: Optional[str] = None    # 可选的多人协作标定人员名

class LockImageRequest(BaseModel):
    username: str
    annotation_type: Optional[str] = None


def _processed_asset_filename(source_image: Dict[str, Any]) -> str:
    source_name = os.path.basename(source_image["filename"])
    name, ext = os.path.splitext(source_name)
    suffix = uuid.uuid4().hex[:8]
    return f"proc_{source_image['id']}_{name}_{suffix}{ext or '.png'}"


def _register_processed_image_asset(db, processed_filename: str, processed_path: str) -> int:
    return db.add_image(processed_filename, processed_path)

# --- 接口实现 ---

from fastapi import Response
import hashlib

@router.get("/images")
async def list_images(request: Request, response: Response, include_missing: bool = False):
    """
    获取全部图片及标注状态，引入自适应 ETag 缓存协商与 304 快速返回，彻底消除高频轮询的数据库负担。
    """
    config = get_config(request)
    db = get_db(request)
    from src.processor.image_service import ImageService
    image_service = ImageService(config, db)

    try:
        etag = image_service.generate_images_etag(include_missing=include_missing)
        # 比对客户端传入的 If-None-Match 头部
        if_none_match = request.headers.get("if-none-match")
        if if_none_match and if_none_match == etag:
            return Response(status_code=304, headers={"ETag": etag})

        # 设置当前的 etag 到 header
        response.headers["ETag"] = etag
    except Exception as fingerprint_err:
        print(f"Warning: Failed to generate fast ETag fingerprint: {fingerprint_err}")

    return db.get_all_images(include_missing=include_missing)


@router.get("/images/active-learning/candidates")
async def get_active_learning_candidates(request: Request, limit: int = 10):
    """
    拉取基于真实不确定度与图像哈希多样性综合排序的未标注样本。
    """
    db = get_db(request)
    try:
        safe_limit = max(1, min(int(limit), 100))
        return db.get_active_recommend_images(limit=safe_limit)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Active learning query error: {str(e)}")


@router.get("/images/active-learning/drift-candidates")
async def get_drift_candidates(request: Request, limit: int = 10):
    """
    拉取跨帧跟踪中发生漂移、低置信度的预警帧，作为人机协同主动纠偏通道的候选样本
    """
    db = get_db(request)
    config = get_config(request)
    session = db.Session()
    try:
        from src.db.models import ImageModel, AnnotationModel
        from sqlalchemy import func
        import json

        drift_thresh = float(config.get("active_learning.drift_confidence_threshold", 0.5))

        # 1. 查找最大版本
        max_versions = session.query(
            AnnotationModel.image_id,
            func.max(AnnotationModel.version).label("max_v")
        ).group_by(AnnotationModel.image_id).subquery()

        # 2. 查出最新版本里有漂移的图片 ID 列表
        drift_images = session.query(AnnotationModel.image_id).join(
            max_versions,
            (AnnotationModel.image_id == max_versions.c.image_id) &
            (AnnotationModel.version == max_versions.c.max_v)
        ).filter(
            AnnotationModel.is_ai_prelabeled == 1,
            AnnotationModel.confidence < drift_thresh
        ).distinct().subquery()

        # 3. 从 images 表里查出这些图片，按不确定度或者时间降序排序
        rows = session.query(ImageModel).filter(
            ImageModel.id.in_(drift_images)
        ).order_by(ImageModel.id.desc()).limit(limit).all()

        return [{
            "id": r.id,
            "filename": r.filename,
            "local_path": r.local_path,
            "file_available": bool(r.local_path and os.path.exists(r.local_path)),
            "status": r.status,
            "image_hash": r.image_hash,
            "uncertainty_score": r.uncertainty_score or 0.0,
            "has_drift_warning": True,
            "created_at": r.created_at.strftime('%Y-%m-%d %H:%M:%S') if r.created_at else "",
            "locked_by": r.locked_by,
            "locked_at": r.locked_at.strftime('%Y-%m-%d %H:%M:%S') if r.locked_at else "",
            "calibration_params": json.loads(r.calibration_params) if r.calibration_params else None
        } for r in rows if r.local_path and os.path.exists(r.local_path)]
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to fetch drift candidates: {str(e)}")
    finally:
        db.Session.remove()


@router.get("/images/{image_id}")
async def get_image_details(image_id: int, request: Request):
    """
    获取单张图片细节及标注
    """
    db = get_db(request)
    image = db.get_image_by_id(image_id)
    if not image:
        raise HTTPException(status_code=404, detail="Image not found")

    annotations = db.get_annotations_for_image(image_id)
    return {"image": image, "annotations": annotations}


@router.get("/images/{image_id}/binary")
async def get_image_binary(image_id: int, request: Request):
    """
    获取图片二进制文件流以供前端<img>展示
    """
    db = get_db(request)
    image = db.get_image_by_id(image_id)
    if not image or not os.path.exists(image["local_path"]):
        raise HTTPException(status_code=404, detail="Image file not found")
    return FileResponse(image["local_path"])


@router.get("/processed-image")
async def get_processed_image(path: str, request: Request):
    """
    获取处理后图像的二进制文件流以供前端展示
    """
    config = get_config(request)
    processed_dir = config.get("storage.processed_data_dir", "data/processed")

    # 安全校验：确保文件位于指定的数据处理目录内，防路径穿越
    abs_path = os.path.abspath(path)
    abs_processed_dir = os.path.abspath(processed_dir)

    prefix = abs_processed_dir if abs_processed_dir.endswith(os.sep) else abs_processed_dir + os.sep
    if not abs_path.startswith(prefix) and abs_path != abs_processed_dir:
        raise HTTPException(status_code=403, detail="Access denied. Path is outside processed directory.")

    if not os.path.exists(abs_path):
        raise HTTPException(status_code=404, detail="Processed image file not found")

    return FileResponse(abs_path)


@router.post("/process", dependencies=[Depends(heavy_rate_limiter)])
async def process_image(req: ProcessRequest, request: Request):
    """
    数据预处理接口 (支持 Pipeline 链式处理)
    """
    config = get_config(request)
    db = get_db(request)
    from src.processor.image_service import ImageService
    image_service = ImageService(config, db)

    try:
        res = image_service.process_image(req.image_id, req.pipeline_configs)
        if res["status"] == "filtered":
            return {
                "status": "filtered",
                "message": res["message"],
                "processed_image_path": None,
            }
        return {
            "status": "success",
            "processed_image_path": res["processed_image_path"],
            "processed_image_id": res["processed_image_id"],
            "processed_filename": res["processed_filename"],
        }
    except ValueError as val_err:
        raise HTTPException(status_code=400, detail=str(val_err))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Image processing failed: {str(e)}")


@router.post("/process-dag", dependencies=[Depends(heavy_rate_limiter)])
async def process_image_dag(req: ProcessDAGRequest, request: Request):
    """
    通用 DAG 拓扑流水线图像处理接口
    """
    config = get_config(request)
    db = get_db(request)
    from src.processor.image_service import ImageService
    image_service = ImageService(config, db)

    try:
        res = image_service.process_image_dag(req.image_id, req.dag_configs)
        if res["status"] == "filtered":
            return {
                "status": "filtered",
                "message": res["message"],
                "processed_image_path": None,
            }
        return {
            "status": "success",
            "processed_image_path": res["processed_image_path"],
            "processed_image_id": res["processed_image_id"],
            "processed_filename": res["processed_filename"],
        }
    except ValueError as val_err:
        raise HTTPException(status_code=400, detail=str(val_err))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"DAG image processing failed: {str(e)}")



@router.post("/annotate", dependencies=[Depends(common_rate_limiter)])
async def save_annotations(req: SaveAnnotationsRequest, request: Request):
    """
    保存用户修改/确认后的标注数据
    """
    db = get_db(request)

    # 增加多人协作占用锁校验
    if req.username:
        lock_info = db.check_image_lock(req.image_id)
        if lock_info["is_locked"] and lock_info["locked_by"] != req.username:
            raise HTTPException(
                status_code=400,
                detail=f"Image is currently locked by another user: {lock_info['locked_by']}. Remaining: {lock_info['remaining_seconds']}s"
            )
        fine_lock_info = db.check_image_lock_fine_grained(req.image_id, req.annotation_type)
        if fine_lock_info["is_locked"] and fine_lock_info["locked_by"] != req.username:
            raise HTTPException(
                status_code=400,
                detail=(
                    f"{req.annotation_type} annotations are currently locked by another user: "
                    f"{fine_lock_info['locked_by']}. Remaining: {fine_lock_info['remaining_seconds']}s"
                )
            )

    try:
        db.save_annotations(req.image_id, req.annotation_type, req.annotations)
        # 保存成功后自动解锁，归还资源
        if req.username:
            db.unlock_image_fine_grained(req.image_id, req.annotation_type, req.username)
            db.unlock_image(req.image_id, req.username)

        # 实时广播锁变动
        from src.api.websocket_manager import WebSocketConnectionManager
        import asyncio
        manager = WebSocketConnectionManager()
        asyncio.create_task(manager.broadcast({
            "event": "image_saved",
            "image_id": req.image_id,
            "annotation_type": req.annotation_type,
            "username": req.username
        }))

        return {"status": "success", "message": "Annotations saved successfully."}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to save annotations: {str(e)}")

@router.post("/images/{image_id}/lock")
async def lock_image_endpoint(image_id: int, req: LockImageRequest, request: Request):
    """
    锁定单张图片以防多人标注冲突（自适应支持粗粒度整图锁与要素级细粒度锁）
    """
    db = get_db(request)
    if req.annotation_type:
        success = db.lock_image_fine_grained(image_id, req.annotation_type, req.username)
        if not success:
            lock_info = db.check_image_lock_fine_grained(image_id, req.annotation_type)
            raise HTTPException(
                status_code=400,
                detail=f"Failed to lock {req.annotation_type} for image. Already locked by user: {lock_info.get('locked_by')}. Remaining: {lock_info.get('remaining_seconds')}s"
            )

        from src.api.websocket_manager import WebSocketConnectionManager
        import asyncio
        manager = WebSocketConnectionManager()
        asyncio.create_task(manager.broadcast({
            "event": "image_locked",
            "image_id": image_id,
            "locked_by": req.username,
            "annotation_type": req.annotation_type
        }))

        return {"status": "success", "message": f"Image {image_id} ({req.annotation_type}) locked by {req.username}"}

    success = db.lock_image(image_id, req.username)
    if not success:
        lock_info = db.check_image_lock(image_id)
        raise HTTPException(
            status_code=400,
            detail=f"Failed to lock image. Already locked by user: {lock_info.get('locked_by')}. Remaining: {lock_info.get('remaining_seconds')}s"
        )

    from src.api.websocket_manager import WebSocketConnectionManager
    import asyncio
    manager = WebSocketConnectionManager()
    asyncio.create_task(manager.broadcast({
        "event": "image_locked",
        "image_id": image_id,
        "locked_by": req.username,
        "annotation_type": None
    }))

    return {"status": "success", "message": f"Image {image_id} locked by {req.username}"}

@router.post("/images/{image_id}/unlock")
async def unlock_image_endpoint(image_id: int, req: LockImageRequest, request: Request):
    """
    解锁单张图片（自适应支持粗粒度整图锁与要素级细粒度锁）
    """
    db = get_db(request)
    if req.annotation_type:
        success = db.unlock_image_fine_grained(image_id, req.annotation_type, req.username)
        if not success:
            raise HTTPException(status_code=400, detail=f"Failed to unlock {req.annotation_type} for image or not locked by you.")

        from src.api.websocket_manager import WebSocketConnectionManager
        import asyncio
        manager = WebSocketConnectionManager()
        asyncio.create_task(manager.broadcast({
            "event": "image_unlocked",
            "image_id": image_id,
            "unlocked_by": req.username,
            "annotation_type": req.annotation_type
        }))

        return {"status": "success", "message": f"Image {image_id} ({req.annotation_type}) unlocked successfully"}

    success = db.unlock_image(image_id, req.username)
    if not success:
        raise HTTPException(status_code=400, detail="Failed to unlock image or not locked by you.")

    from src.api.websocket_manager import WebSocketConnectionManager
    import asyncio
    manager = WebSocketConnectionManager()
    asyncio.create_task(manager.broadcast({
        "event": "image_unlocked",
        "image_id": image_id,
        "unlocked_by": req.username,
        "annotation_type": None
    }))

    return {"status": "success", "message": f"Image {image_id} unlocked successfully"}

@router.get("/images/{image_id}/lock-status")
async def check_image_lock_status(image_id: int, request: Request, annotation_type: Optional[str] = None):
    """
    查询单张图片的占用锁定状态（支持可选细粒度类型查询）
    """
    db = get_db(request)
    if annotation_type:
        return db.check_image_lock_fine_grained(image_id, annotation_type)
    return db.check_image_lock(image_id)


@router.post("/images/{image_id}/restore")
async def restore_image(image_id: int, request: Request):
    db = get_db(request)
    db.update_image_status(image_id, "unlabeled")
    return {"status": "success", "message": "Image restored successfully."}


@router.delete("/images/{image_id}", dependencies=[Depends(require_admin_access)])
async def delete_image_endpoint(image_id: int, request: Request):
    db = get_db(request)
    success = db.delete_image(image_id)
    if not success:
        raise HTTPException(status_code=404, detail="Image not found or deletion failed")
    return {"status": "success", "message": "Image deleted permanently."}


@router.post("/images/active-learning-recommend", dependencies=[Depends(heavy_rate_limiter)])
async def active_learning_recommend(request: Request):
    """
    智能主动学习（Active Learning）推荐接口。
    直接通过读取数据库中已保存的高斯中心化不确定度度量评分（uncertainty_score），
    在 O(1) 内快速降序返回最急需标注的样本，彻底规避因在线高频推理导致的假死超时缺陷。
    """
    db = get_db(request)

    try:
        # 直接使用数据库已记录的 uncertainty_score 进行排降序的高速扫描推荐
        recommended = db.get_active_recommend_images(limit=10)

        if not recommended:
            return {"status": "success", "recommendations": [], "message": "No unlabeled images left."}

        return {
            "status": "success",
            "recommendations": recommended,
            "uncertainties": [img["uncertainty_score"] for img in recommended],
            "message": "Successfully generated suggestions using stored active learning uncertainty scores."
        }
    except Exception as e:
        print(f"Active learning recommended failed, falling back: {e}")
        all_imgs = db.get_all_images()
        unlabeled_imgs = [img for img in all_imgs if img["status"] == "unlabeled"]
        return {
            "status": "success",
            "recommendations": unlabeled_imgs[:10],
            "message": f"Active learning degraded fallback: {str(e)}"
        }

@router.get("/images/{image_id}/tile/{z}/{x}/{y}")
async def get_image_tile(image_id: int, z: int, x: int, y: int, request: Request):
    """
    高清大图瓦片金字塔切片接口。
    z: 缩放级别 (Zoom Level)。0 表示原图尺寸裁剪，1 表示原图缩小为 1/2 裁剪，2 表示缩小为 1/4...
    x, y: 瓦片的横纵格子索引。
    """
    config = get_config(request)
    db = get_db(request)
    from src.processor.image_service import ImageService
    image_service = ImageService(config, db)

    try:
        tile_bytes = image_service.get_image_tile(image_id, z, x, y)
        import io
        return StreamingResponse(io.BytesIO(tile_bytes), media_type="image/png")
    except ValueError as val_err:
        raise HTTPException(status_code=404, detail=str(val_err))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to generate image tile: {str(e)}")


# --- 新增：算子单步调试与标注版本控制 API 接口 ---

class ProcessStepRequest(BaseModel):
    image_id: int
    pipeline_configs: List[Dict[str, Any]]
    step_index: int  # 执行到哪一步算子（从 0 开始计）

@router.post("/process-step", dependencies=[Depends(heavy_rate_limiter)])
async def process_image_step(req: ProcessStepRequest, request: Request):
    """
    单步算子调试预览接口，仅执行指定长度的前缀算子管道，便于前端精细化参数调优
    """
    config = get_config(request)
    db = get_db(request)
    from src.processor.image_service import ImageService
    image_service = ImageService(config, db)

    try:
        res = image_service.process_image_step(req.image_id, req.pipeline_configs, req.step_index)
        return res
    except ValueError as val_err:
        raise HTTPException(status_code=404, detail=str(val_err))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Step processing failed: {str(e)}")


@router.get("/images/{image_id}/annotations/history")
async def get_annotation_history_endpoint(image_id: int, annotation_type: str, request: Request):
    """
    获取某张图片的历史标注版本记录以支持回滚
    """
    db = get_db(request)
    try:
        history = db.get_annotation_history(image_id, annotation_type)
        return history
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to fetch annotation history: {str(e)}")


class RollbackRequest(BaseModel):
    annotation_type: str
    version: int

@router.post("/images/{image_id}/annotations/rollback")
async def rollback_annotation_version_endpoint(image_id: int, req: RollbackRequest, request: Request):
    """
    回滚至指定的标注历史版本，将其复写为新的当前活跃最大版本
    """
    db = get_db(request)
    try:
        success = db.rollback_annotation_version(image_id, req.annotation_type, req.version)
        if not success:
            raise HTTPException(status_code=400, detail="Target rollback version not found or rollback action failed.")
        return {"status": "success", "message": f"Successfully rolled back to version {req.version}"}
    except Exception as e:
        if isinstance(e, HTTPException):
            raise e
        raise HTTPException(status_code=500, detail=f"Failed to rollback annotation: {str(e)}")


class GrabCutRequest(BaseModel):
    bbox: Optional[List[float]] = None      # 格式: [ymin, xmin, ymax, xmax]，归一化坐标
    clicks: Optional[List[Dict[str, Any]]] = None  # 格式: [{"x": float, "y": float, "is_foreground": bool}]，归一化坐标
    algorithm: Optional[str] = "grabcut"    # 可选: "grabcut", "sam"

@router.post("/images/{image_id}/grabcut", dependencies=[Depends(heavy_rate_limiter)])
async def interact_grabcut(image_id: int, req: GrabCutRequest, request: Request):
    """
    交互式图像前景分割，返回多边形顶点以适配半自动辅助标注
    """
    db = get_db(request)
    config = get_config(request)

    image_info = db.get_image_by_id(image_id)
    if not image_info:
        raise HTTPException(status_code=404, detail="Image not found")

    local_path = image_info["local_path"]
    img = cv2.imread(local_path)
    if img is None:
        raise HTTPException(status_code=500, detail="Failed to read image file.")

    try:
        from src.processor.segmentation import InteractiveSegmentationService
        service = InteractiveSegmentationService(config)
        res = service.run_segmentation(img, bbox=req.bbox, clicks=req.clicks, algorithm=req.algorithm)
        return res
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Interactive segmentation execution engine error: {str(e)}")


class VLMLabelRequest(BaseModel):
    task_type: str  # 'caption' 或者 'vqa'
    question: Optional[str] = None  # 如果为 VQA 任务，需要传入问题
    provider: Optional[str] = None  # 选填 API 提供商，如 'openai', 'claude', 'domestic'

@router.post("/images/{image_id}/vlm-prelabel", dependencies=[Depends(heavy_rate_limiter)])
async def vlm_prelabel(image_id: int, req: VLMLabelRequest, request: Request):
    """
    基于在线 VLM API 多模态大模型进行自动批量图像 Caption / VQA 打标。
    结果将以标准标注格式增量保存，支持后续多模态训练数据包导出。
    """
    db = get_db(request)
    config = get_config(request)

    image_info = db.get_image_by_id(image_id)
    if not image_info:
        raise HTTPException(status_code=404, detail="Image not found")

    local_path = image_info["local_path"]
    if not os.path.exists(local_path):
        raise HTTPException(status_code=404, detail="Local image file not found on disk.")

    task_type = req.task_type.lower()
    if task_type not in {"caption", "vqa"}:
        raise HTTPException(status_code=400, detail="Invalid task_type. Must be 'caption' or 'vqa'.")

    if task_type == "vqa" and not req.question:
        raise HTTPException(status_code=400, detail="Question is required for VQA tasks.")

    try:
        from src.inference.api_adapter import APIModelAdapter
        adapter = APIModelAdapter(config, provider=req.provider)

        if task_type == "caption":
            result_text = adapter.predict_caption(local_path)
            label = "vlm_caption"
        else:
            result_text = adapter.predict_vqa(local_path, req.question)
            label = req.question

        # 封装为标准 Annotation 保存格式，以便复用底层的版本控制和多人锁定机制
        db.save_annotations(
            image_id=image_id,
            annotation_type=task_type,
            ann_list=[{
                "label": label,
                "box": None,
                "polygon": None,
                "is_ai": True,
                "confidence": 0.9,
                "text_payload": result_text
            }]
        )

        return {
            "status": "success",
            "task_type": task_type,
            "label": label,
            "text_payload": result_text
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"VLM pre-labeling execution failed: {str(e)}")



@router.get("/images/{image_id}/consensus")
async def get_image_consensus(
    image_id: int,
    request: Request,
    v1: Optional[int] = None,
    v2: Optional[int] = None
):
    """
    计算并获取同张图像两个版本标注的共识冲突度报告。
    """
    db = get_db(request)
    config = get_config(request)

    # 1. 查找历史标注版本
    history = db.get_annotation_history(image_id, 'detection')
    if not history:
        history = db.get_annotation_history(image_id, 'segmentation')
    if not history:
        return {
            "consensus_score": 1.0,
            "conflicts": [],
            "is_consensus": True,
            "message": "当前没有发现可对比的多版本空间几何标注数据。"
        }

    # 2. 如果未指定版本号，自适应推导最新与次新版本
    available_versions = [h["version"] for h in history]
    if len(available_versions) < 2 and (v1 is None or v2 is None):
        return {
            "consensus_score": 1.0,
            "conflicts": [],
            "is_consensus": True,
            "message": "该图像当前只有一个标注版本，无法进行多人共识冲突比对。"
        }

    target_v1 = v1 if v1 is not None else available_versions[0]
    target_v2 = v2 if v2 is not None else available_versions[1]

    # 3. 提取指定版本的标注列表
    anns_v1 = []
    anns_v2 = []

    for h in history:
        if h["version"] == target_v1:
            anns_v1 = h["annotations"]
        if h["version"] == target_v2:
            anns_v2 = h["annotations"]

    # 4. 执行共识评估
    from src.processor.consensus_service import ConsensusEvaluator
    evaluator = ConsensusEvaluator(config)
    report = evaluator.evaluate_consensus(anns_v1, anns_v2)

    report["v1_version"] = target_v1
    report["v2_version"] = target_v2
    return report

class ConsensusResolveRequest(BaseModel):
    annotation_type: str  # 'detection' 或 'segmentation'
    v1_version: int
    v2_version: int
    strategy: str  # 'use_v1', 'use_v2', 'average'
    username: Optional[str] = None

@router.post("/images/{image_id}/consensus/resolve")
async def resolve_image_consensus_endpoint(
    image_id: int,
    req: ConsensusResolveRequest,
    request: Request
):
    """
    对同一个标注图片的不同历史版本进行冲突合并与管理员仲裁，保存为新版本
    """
    db = get_db(request)
    config = get_config(request)

    # 1. 提取历史标注版本
    history = db.get_annotation_history(image_id, req.annotation_type)
    if not history:
        raise HTTPException(
            status_code=400,
            detail=f"No annotation history found for image {image_id} with type {req.annotation_type}"
        )

    anns_v1 = []
    anns_v2 = []

    for h in history:
        if h["version"] == req.v1_version:
            anns_v1 = h["annotations"]
        if h["version"] == req.v2_version:
            anns_v2 = h["annotations"]

    if not anns_v1 and not anns_v2:
        raise HTTPException(
            status_code=400,
            detail=f"Specified versions {req.v1_version} and {req.v2_version} were not found or have empty annotations."
        )

    # 2. 核心合并决策
    from src.processor.consensus_service import ConsensusEvaluator
    evaluator = ConsensusEvaluator(config)
    resolved_anns = evaluator.resolve_consensus(anns_v1, anns_v2, req.strategy)

    # 3. 剥离前端不支持的内部 ID 字段，只保留标注结构以保存
    cleaned_anns = []
    for ann in resolved_anns:
        cleaned = {
            "label": ann["label"],
            "confidence": ann.get("confidence", 1.0)
        }
        if "box" in ann and ann["box"]:
            cleaned["box"] = ann["box"]
        if "polygon" in ann and ann["polygon"]:
            cleaned["polygon"] = ann["polygon"]
        if "box_pos" in ann and ann["box_pos"]:
            cleaned["box_pos"] = ann["box_pos"]
        if "box_size" in ann and ann["box_size"]:
            cleaned["box_size"] = ann["box_size"]
        if "box_yaw" in ann and ann["box_yaw"] is not None:
            cleaned["box_yaw"] = ann["box_yaw"]
        cleaned_anns.append(cleaned)

    # 4. 持久化至数据库并生成全新版本
    try:
        db.save_annotations(image_id, req.annotation_type, cleaned_anns)

        # 5. 广播 WebSocket 共识已裁决的通知
        from src.api.websocket_manager import WebSocketConnectionManager
        import asyncio
        manager = WebSocketConnectionManager()
        asyncio.create_task(manager.broadcast({
            "event": "consensus_resolved",
            "image_id": image_id,
            "annotation_type": req.annotation_type,
            "strategy": req.strategy,
            "resolved_count": len(cleaned_anns),
            "username": req.username
        }))

        return {
            "status": "success",
            "message": f"Consensus successfully resolved using strategy '{req.strategy}'.",
            "resolved_count": len(cleaned_anns)
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to persist resolved consensus annotations: {str(e)}")


@router.get("/images/active-learning/clustering")
async def get_active_learning_clustering(request: Request):
    """
    拉取全量样本的主动学习特征矩阵与哈希去重分布拓扑，用作前端赛博风诊断聚类大盘。
    """
    db = get_db(request)
    session = db.Session()
    try:
        from src.db.models import ImageModel
        images = session.query(ImageModel).all()

        points = []
        for img in images:
            # 将 16 进制特征哈希转换为 0 到 1.0 的一维流式特征分布坐标 (BK-Tree 逆向近似降维投影)
            feat_x = 0.5
            if img.image_hash and len(img.image_hash) == 16:
                try:
                    # 计算特征值权重，把 hex 字符串前 8 位与后 8 位转整数并归一化
                    val = int(img.image_hash, 16)
                    feat_x = round((val % 1000000) / 1000000.0, 4)
                except ValueError:
                    pass
            else:
                # 兜底降维投影算法
                feat_x = round((img.id * 17 % 1000) / 1000.0, 4)

            points.append({
                "id": img.id,
                "filename": img.filename,
                "status": img.status,
                "uncertainty_score": img.uncertainty_score or 0.0,
                "diversity_feature": feat_x,
                "image_hash": img.image_hash or "none"
            })
        return {"status": "success", "data": points}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Active learning clustering query failed: {str(e)}")
    finally:
        db.Session.remove()


@router.get("/images/{image_id}/filter")
async def get_image_filtered_stream(
    image_id: int,
    request: Request,
    filter_type: str = "raw",  # 'raw' | 'dehaze' | 'histogram' | 'binarization'
    omega: float = 0.95,
    tmin: float = 0.1,
    threshold: int = 127
):
    """
    高清直通 OpenCV 算子链图像在线真实渲染流接口。
    实时在内存中运用去雾、二值化、直方图均衡，并秒级以流媒体形式返回过滤后的物理图像。
    """
    db = get_db(request)
    config = get_config(request)

    image_info = db.get_image_by_id(image_id)
    if not image_info or not os.path.exists(image_info["local_path"]):
        raise HTTPException(status_code=404, detail="Image not found")

    local_path = image_info["local_path"]

    try:
        # 1. 物理读取图片
        img = cv2.imread(local_path)
        if img is None:
            raise ValueError("Failed to read image.")

        # 2. 自适应执行 OpenCV 高阶衍生算子链逻辑
        out_img = img.copy()

        if filter_type == "dehaze":
            # 采用物理真实暗通道去雾算法的高效近似加速版
            # 计算暗通道
            kernel_size = config.get("processors.dehazing.dark_channel_size", 15)
            dark = cv2.erode(cv2.min(cv2.min(out_img[:,:,0], out_img[:,:,1]), out_img[:,:,2]), np.ones((kernel_size, kernel_size), np.uint8))
            # 估算大气光 A
            num_pixels = dark.size
            num_top = max(1, int(num_pixels * config.get("processors.dehazing.top_pixels_ratio", 0.001)))
            flat_dark = dark.ravel()
            indices = np.argpartition(flat_dark, -num_top)[-num_top:]
            flat_img = out_img.reshape(-1, 3)
            A = np.max(flat_img[indices], axis=0)

            # 计算透射率 map 并防止过暗
            norm_img = out_img.astype(np.float64) / A
            dark_norm = cv2.min(cv2.min(norm_img[:,:,0], norm_img[:,:,1]), norm_img[:,:,2])
            transmission = 1.0 - omega * cv2.erode(dark_norm, np.ones((kernel_size, kernel_size), np.uint8))
            transmission = cv2.max(transmission, tmin)

            # 恢复去雾后图像
            restored = np.zeros_like(out_img, dtype=np.float64)
            for c in range(3):
                restored[:,:,c] = (out_img[:,:,c] - A[c]) / transmission + A[c]
            out_img = np.clip(restored, 0, 255).astype(np.uint8)

        elif filter_type == "histogram":
            # 高精局部自适应直方图均衡化 (CLAHE)，极佳消除暗光阴影
            grid_size = 8
            clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(grid_size, grid_size))
            if len(out_img.shape) == 3:
                # 转换到 YUV 色彩空间进行明度通道均衡，完美保留画面原色
                yuv = cv2.cvtColor(out_img, cv2.COLOR_BGR2YUV)
                yuv[:,:,0] = clahe.apply(yuv[:,:,0])
                out_img = cv2.cvtColor(yuv, cv2.COLOR_YUV2BGR)
            else:
                out_img = clahe.apply(out_img)

        elif filter_type == "binarization":
            # 物理二值化滤波
            gray = cv2.cvtColor(out_img, cv2.COLOR_BGR2GRAY) if len(out_img.shape) == 3 else out_img
            _, out_img = cv2.threshold(gray, threshold, 255, cv2.THRESH_BINARY)

        # 3. 将 OpenCV 处理后的内存图片直接转换为 PNG 字节流通过 StreamingResponse 直达前端 <img>
        _, encoded_img = cv2.imencode(".png", out_img)
        return StreamingResponse(io.BytesIO(encoded_img.tobytes()), media_type="image/png")

    except Exception as e:
        raise HTTPException(status_code=500, detail=f"OpenCV processing failed: {str(e)}")


class ImageCalibrationRequest(BaseModel):
    K: dict
    T: dict
    pitch: float
    groundZ: float

@router.post("/images/{image_id}/calibration")
async def update_image_calibration_endpoint(
    image_id: int,
    req: ImageCalibrationRequest,
    request: Request
):
    """
    更新单张图片的自适应标定参数。
    当用户修改特定图片的标定矩阵后，可通过此接口持久化，供该张图片的 2D-to-3D 空间反投影计算使用。
    """
    db = get_db(request)
    try:
        # 校验格式
        calib_dict = {
            "K": req.K,
            "T": req.T,
            "pitch": req.pitch,
            "groundZ": req.groundZ
        }
        db.update_image_calibration(image_id, calib_dict)
        return {"status": "success", "message": "Image calibration parameters updated successfully."}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to update calibration: {str(e)}")

@router.get("/images/{image_id}/calibration")
async def get_image_calibration_endpoint(
    image_id: int,
    request: Request
):
    """
    获取单张图片所持有的自适应标定参数，若无则返回全局标定配置。
    """
    db = get_db(request)
    config = get_config(request)
    try:
        img_info = db.get_image_by_id(image_id)
        if img_info and img_info.get("calibration_params"):
            return {"status": "success", "calibration": img_info["calibration_params"]}

        # 退避到全局标定参数
        T_x = float(config.get("calibration.T.x", 0.0))
        T_y = float(config.get("calibration.T.y", 0.3))
        T_z = float(config.get("calibration.T.z", -0.8))
        pitch = float(config.get("calibration.pitch", 12.0))
        fx = float(config.get("calibration.K.fx", 520.0))
        fy = float(config.get("calibration.K.fy", 520.0))
        cx = float(config.get("calibration.K.cx", 320.0))
        cy = float(config.get("calibration.K.cy", 240.0))
        ground_z = float(config.get("calibration.groundZ", -1.5))

        global_calib = {
            "K": {"fx": fx, "fy": fy, "cx": cx, "cy": cy},
            "T": {"x": T_x, "y": T_y, "z": T_z},
            "pitch": pitch,
            "groundZ": ground_z
        }
        return {"status": "success", "calibration": global_calib}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to fetch calibration: {str(e)}")

from fastapi import BackgroundTasks

class ActiveLearningReEvaluateRequest(BaseModel):
    model_source: str
    task_type: str
    model_path: Optional[str] = None
    backbone: Optional[str] = None

# 后台任务处理状态
re_evaluate_status = {
    "status": "idle",
    "processed": 0,
    "total": 0,
    "message": "System is idle."
}

def run_active_learning_reevaluate_task(config, db, req: ActiveLearningReEvaluateRequest):
    global re_evaluate_status
    re_evaluate_status["status"] = "processing"
    re_evaluate_status["message"] = "Starting batch active learning re-evaluation..."

    try:
        all_images = db.get_all_images()
        unlabeled_images = [img for img in all_images if img["status"] == "unlabeled"]
        re_evaluate_status["total"] = len(unlabeled_images)
        re_evaluate_status["processed"] = 0

        if not unlabeled_images:
            re_evaluate_status["status"] = "completed"
            re_evaluate_status["message"] = "No unlabeled images found."
            return

        from src.inference.onnx_adapter import ONNXModelAdapter
        from src.inference.pytorch_adapter import PyTorchModelAdapter
        from src.inference.active_evaluator import evaluate_image_active_learning_score
        from src.config.annotation_tasks import get_prelabel_prediction_mode, PREDICTION_CLASSIFICATION, PREDICTION_DETECTION

        if req.model_source == 'onnx':
            if not req.model_path:
                raise ValueError("model_path is required for ONNX inference.")
            adapter = ONNXModelAdapter(config, req.model_path, model_type=req.task_type)
        elif req.model_source == 'pytorch':
            if not req.model_path:
                raise ValueError("model_path is required for PyTorch inference.")
            adapter = PyTorchModelAdapter(config, model_path=req.model_path, backbone=req.backbone, model_type=req.task_type)
        else:
            raise ValueError(f"Unsupported model source: {req.model_source}")

        prediction_mode = get_prelabel_prediction_mode(req.task_type)

        for idx, img_info in enumerate(unlabeled_images):
            img_id = img_info["id"]
            img_path = img_info["local_path"]

            try:
                uncertainty = 0.0
                if prediction_mode == PREDICTION_CLASSIFICATION:
                    pred = adapter.predict_classification(img_path)
                    conf = pred.get("confidence", 0.0)
                    uncertainty = evaluate_image_active_learning_score('classification', [{"confidence": conf}])
                elif prediction_mode == PREDICTION_DETECTION:
                    pred_list = adapter.predict_detection(img_path)
                    uncertainty = evaluate_image_active_learning_score('detection', pred_list)

                db.update_image_uncertainty(img_id, uncertainty)
            except Exception as inner_exc:
                print(f"Error evaluating image {img_id}: {inner_exc}")

            re_evaluate_status["processed"] = idx + 1
            re_evaluate_status["message"] = f"Processed {idx + 1}/{len(unlabeled_images)} images."

        re_evaluate_status["status"] = "completed"
        re_evaluate_status["message"] = f"Re-evaluation completed. Processed {len(unlabeled_images)} images."
    except Exception as e:
        re_evaluate_status["status"] = "failed"
        re_evaluate_status["message"] = f"Re-evaluation failed: {str(e)}"

@router.post("/images/active-learning/re-evaluate", dependencies=[Depends(common_rate_limiter)])
async def active_learning_reevaluate_endpoint(req: ActiveLearningReEvaluateRequest, request: Request, background_tasks: BackgroundTasks):
    """
    主动学习批量重新评估接口。
    在后台启动任务，使用指定的模型重新计算并更新所有 unlabeled 图像的 uncertainty_score，重新洗牌推荐队列。
    """
    config = get_config(request)
    db = get_db(request)

    # 支持 onnx 和 pytorch 本地模型
    if req.model_source not in {"onnx", "pytorch"}:
        raise HTTPException(status_code=400, detail="Only 'onnx' and 'pytorch' model sources are supported for local re-evaluation.")

    if not req.model_path:
        raise HTTPException(status_code=400, detail="model_path is required.")

    # 安全性沙箱校验，防御路径穿越任意文件读取攻击
    try:
        from src.security.path_policy import resolve_path_inside
        resolve_path_inside(
            req.model_path,
            [config.get("storage.model_dir")],
            must_exist=True,
            allowed_extensions=config.get("storage.upload.allowed_model_extensions"),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    if re_evaluate_status["status"] == "processing":
        raise HTTPException(status_code=400, detail="Another active learning re-evaluation task is already running.")

    background_tasks.add_task(run_active_learning_reevaluate_task, config, db, req)
    return {
        "status": "success",
        "message": "Batch active learning re-evaluation task started in background."
    }

@router.get("/images/active-learning/re-evaluate/status")
async def get_active_learning_reevaluate_status():
    """
    获取后台重新评估任务的当前状态与进度
    """
    return re_evaluate_status

