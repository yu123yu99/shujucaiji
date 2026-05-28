import os
import cv2
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel
from typing import List, Dict, Any

from src.config.config_manager import ConfigManager
from src.db.db_manager import DBManager
from src.processor.pipeline import ImageProcessingPipeline

router = APIRouter()

# --- 请求数据模型（Pydantic 验证） ---
class ProcessRequest(BaseModel):
    image_id: int
    pipeline_configs: List[Dict[str, Any]]  # 例如: [{"type": "mean_filter", "params": {"kernel_size": 3}}]

class SaveAnnotationsRequest(BaseModel):
    image_id: int
    annotation_type: str  # 'classification', 'detection'
    annotations: List[Dict[str, Any]] # 格式如：[{"label": "dog", "box": [0.1, 0.2, 0.5, 0.6], "is_ai": false}]

# --- 辅助方法 ---
def get_db(request: Request) -> DBManager:
    return request.app.state.db

def get_config(request: Request) -> ConfigManager:
    return request.app.state.config

# --- 接口实现 ---

@router.get("/images")
async def list_images(request: Request):
    """
    获取全部图片及标注状态
    """
    db = get_db(request)
    return db.get_all_images()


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


@router.post("/process")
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
        
        processed_path = os.path.join(processed_dir, f"proc_{image_info['filename']}")
        cv2.imwrite(processed_path, processed_img)
        
        # 4. 自动计算特征指纹并更新至数据库，完成去重资产沉淀
        try:
            from src.processor.data_cleaner import DuplicateDetectionProcessor
            cleaner = DuplicateDetectionProcessor(config)
            h_val = cleaner.compute_ahash(processed_img)
            db.update_image_hash(req.image_id, h_val)
        except Exception as ex:
            print(f"Error updating image hash fingerprint: {ex}")
            
        return {"status": "success", "processed_image_path": processed_path}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Image processing failed: {str(e)}")


@router.post("/annotate")
async def save_annotations(req: SaveAnnotationsRequest, request: Request):
    """
    保存用户修改/确认后的标注数据
    """
    db = get_db(request)
    try:
        db.save_annotations(req.image_id, req.annotation_type, req.annotations)
        return {"status": "success", "message": "Annotations saved successfully."}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to save annotations: {str(e)}")


@router.post("/images/{image_id}/restore")
async def restore_image(image_id: int, request: Request):
    db = get_db(request)
    db.update_image_status(image_id, "unlabeled")
    return {"status": "success", "message": "Image restored successfully."}


@router.delete("/images/{image_id}")
async def delete_image_endpoint(image_id: int, request: Request):
    db = get_db(request)
    success = db.delete_image(image_id)
    if not success:
        raise HTTPException(status_code=404, detail="Image not found or deletion failed")
    return {"status": "success", "message": "Image deleted permanently."}
