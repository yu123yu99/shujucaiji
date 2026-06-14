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
    db = get_db(request)

    # 极速轻量级比对指纹生成
    try:
        session = db.Session()
        from src.db.models import ImageModel, AnnotationModel
        from sqlalchemy import func
        # 1. 瞬间抓取图片和标注的数据总盘指纹，SQLite 对主键 Max 和 Count 耗时微秒级，几乎无开销
        max_img_id = session.query(func.max(ImageModel.id)).scalar() or 0
        img_count = session.query(func.count(ImageModel.id)).scalar() or 0
        ann_count = session.query(func.count(AnnotationModel.id)).scalar() or 0
        locked_count = session.query(func.count(ImageModel.id)).filter(ImageModel.locked_by.isnot(None)).scalar() or 0
        image_paths = session.query(ImageModel.local_path).all()
        available_count = sum(
            1
            for (local_path,) in image_paths
            if local_path and os.path.exists(local_path)
        )

        fingerprint = f"{max_img_id}_{img_count}_{available_count}_{ann_count}_{locked_count}_{include_missing}"
        etag = f'W/"{hashlib.md5(fingerprint.encode()).hexdigest()}"'

        # 比对客户端传入的 If-None-Match 头部
        if_none_match = request.headers.get("if-none-match")
        if if_none_match and if_none_match == etag:
            return Response(status_code=304, headers={"ETag": etag})

        # 设置当前的 etag 到 header
        response.headers["ETag"] = etag
    except Exception as fingerprint_err:
        print(f"Warning: Failed to generate fast ETag fingerprint: {fingerprint_err}")
    finally:
        db.Session.remove()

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

    image_info = db.get_image_by_id(req.image_id)
    if not image_info:
        raise HTTPException(status_code=404, detail="Image not found")

    local_path = image_info["local_path"]

    try:
        # 1. 加载图片
        img = cv2.imread(local_path)
        if img is None:
            raise ValueError("Failed to read image file.")

        # 2. 构建并执行预处理管道
        pipeline = ImageProcessingPipeline.from_config_list(config, req.pipeline_configs, db=db)
        processed_img = pipeline.execute(img)

        # 物理过滤检测
        if processed_img is None:
            db.update_image_status(req.image_id, "discarded")
            return {"status": "filtered", "message": "Image was filtered and moved to trash.", "processed_image_path": None}

        # 3. 将处理后的图像存入输出目录
        processed_dir = config.get("storage.processed_data_dir", "data/processed")
        os.makedirs(processed_dir, exist_ok=True)

        processed_filename = _processed_asset_filename(image_info)
        processed_path = os.path.join(processed_dir, processed_filename)
        cv2.imwrite(processed_path, processed_img)
        processed_image_id = _register_processed_image_asset(db, processed_filename, processed_path)

        # 4. 自动计算特征指纹并更新至数据库，完成去重资产沉淀
        try:
            from src.processor.data_cleaner import DuplicateDetectionProcessor
            cleaner = DuplicateDetectionProcessor(config)
            h_val = cleaner.compute_ahash(processed_img)
            db.update_image_hash(req.image_id, h_val)
            db.update_image_hash(processed_image_id, h_val)
        except Exception as ex:
            print(f"Error updating image hash fingerprint: {ex}")

        return {
            "status": "success",
            "processed_image_path": processed_path,
            "processed_image_id": processed_image_id,
            "processed_filename": processed_filename,
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Image processing failed: {str(e)}")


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
    db = get_db(request)
    image_info = db.get_image_by_id(image_id)
    if not image_info or not os.path.exists(image_info["local_path"]):
        raise HTTPException(status_code=404, detail="Image not found")

    local_path = image_info["local_path"]
    config = get_config(request)
    tile_size = int(config.get("processors.tile_pyramid.tile_size", 256))
    max_size = int(config.get("processors.tile_cache.max_size", 1000))

    from PIL import Image
    import io
    from src.processor.tile_cache import tile_cache_manager

    cache_key = f"tile_{image_id}_{z}_{x}_{y}"
    cached_data = tile_cache_manager.get(cache_key)
    if cached_data is not None:
        return StreamingResponse(io.BytesIO(cached_data), media_type="image/png")

    try:
        # 惰性打开图像，Pillow 不会瞬间全量解码，降低内存尖峰
        with Image.open(local_path) as img:
            W, H = img.size

            # 计算当前缩放级别 z 对应的原图像素区域坐标
            scale = 2 ** z
            src_x1 = x * tile_size * scale
            src_y1 = y * tile_size * scale
            src_x2 = (x + 1) * tile_size * scale
            src_y2 = (y + 1) * tile_size * scale

            # 边界过滤：如果不重叠，返回全透明瓦片
            if src_x1 >= W or src_y1 >= H or src_x2 <= 0 or src_y2 <= 0:
                empty_tile = Image.new("RGBA", (tile_size, tile_size), (0, 0, 0, 0))
                buf = io.BytesIO()
                empty_tile.save(buf, format="PNG")
                tile_bytes = buf.getvalue()
                tile_cache_manager.set(cache_key, tile_bytes, max_size)
                buf.seek(0)
                return StreamingResponse(buf, media_type="image/png")

            crop_x1 = max(0, src_x1)
            crop_y1 = max(0, src_y1)
            crop_x2 = min(W, src_x2)
            crop_y2 = min(H, src_y2)

            cropped = img.crop((crop_x1, crop_y1, crop_x2, crop_y2))

            # 计算裁剪图在瓦片中的缩放后大小
            dest_w = int((crop_x2 - crop_x1) / scale)
            dest_h = int((crop_y2 - crop_y1) / scale)

            if dest_w <= 0 or dest_h <= 0:
                empty_tile = Image.new("RGBA", (tile_size, tile_size), (0, 0, 0, 0))
                buf = io.BytesIO()
                empty_tile.save(buf, format="PNG")
                tile_bytes = buf.getvalue()
                tile_cache_manager.set(cache_key, tile_bytes, max_size)
                buf.seek(0)
                return StreamingResponse(buf, media_type="image/png")

            resized = cropped.resize((dest_w, dest_h), Image.Resampling.BILINEAR)

            # 创建完整瓦片，粘贴缩放后的图片，周围填充透明
            tile = Image.new("RGBA", (tile_size, tile_size), (0, 0, 0, 0))
            paste_x = int((crop_x1 - src_x1) / scale)
            paste_y = int((crop_y1 - src_y1) / scale)
            tile.paste(resized, (paste_x, paste_y))

            buf = io.BytesIO()
            tile.save(buf, format="PNG")
            tile_bytes = buf.getvalue()
            tile_cache_manager.set(cache_key, tile_bytes, max_size)
            buf.seek(0)
            return StreamingResponse(buf, media_type="image/png")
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

    image_info = db.get_image_by_id(req.image_id)
    if not image_info:
        raise HTTPException(status_code=404, detail="Image not found")

    local_path = image_info["local_path"]

    try:
        # 1. 加载图片
        img = cv2.imread(local_path)
        if img is None:
            raise ValueError("Failed to read image file.")

        # 2. 截断 pipeline 逻辑，只组装执行前 step_index + 1 个算子
        truncated_configs = req.pipeline_configs[:req.step_index + 1]

        # 3. 构建并执行预处理管道
        pipeline = ImageProcessingPipeline.from_config_list(config, truncated_configs, db=db)
        processed_img = pipeline.execute(img)

        if processed_img is None:
            return {"status": "filtered", "message": f"Image was filtered at step {req.step_index}.", "processed_image_path": None}

        # 4. 存入临时调试输出目录，返回图像文件路径
        processed_dir = config.get("storage.processed_data_dir", "data/processed")
        os.makedirs(processed_dir, exist_ok=True)

        step_filename = f"step_{req.step_index}_{image_info['filename']}"
        processed_path = os.path.join(processed_dir, step_filename)
        cv2.imwrite(processed_path, processed_img)

        return {"status": "success", "processed_image_path": processed_path}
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

@router.post("/images/{image_id}/grabcut", dependencies=[Depends(heavy_rate_limiter)])
async def interact_grabcut(image_id: int, req: GrabCutRequest, request: Request):
    """
    交互式 GrabCut 前景分割，返回多边形顶点以适配半自动辅助标注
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
        from src.processor.segmentation import InteractiveGrabCutService
        service = InteractiveGrabCutService(config)
        polygons = service.run_segmentation(img, bbox=req.bbox, clicks=req.clicks)
        return {"status": "success", "polygons": polygons}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"GrabCut execution engine error: {str(e)}")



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
