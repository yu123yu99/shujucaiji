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


@router.post("/images/active-learning-recommend")
async def active_learning_recommend(request: Request):
    """
    智能主动学习（Active Learning）推荐接口。
    基于已有的微调分类模型对所有未标注（unlabeled）图片执行预测，
    根据预测置信度的“最不确定度”（越接近 0.5 最迷惑）进行排序，
    优先推荐最需要人工标注的图片，提高数据反哺训练效率。
    """
    config = get_config(request)
    db = get_db(request)
    
    # 1. 查找全部未标注图片
    all_imgs = db.get_all_images()
    unlabeled_imgs = [img for img in all_imgs if img["status"] == "unlabeled"]
    
    if not unlabeled_imgs:
        return {"status": "success", "recommendations": [], "message": "No unlabeled images left."}
        
    # 2. 定位微调模型路径，优先载入 best 分类模型，若无可载入底座默认权重
    model_dir = config.get("storage.model_dir", "data/models")
    best_pth = os.path.join(model_dir, "finetuned_model_best.pth")
    
    # 默认回退（若未微调过或模型不存在，则直接按顺序返回，平滑兜底）
    if not os.path.exists(best_pth):
        return {
            "status": "success", 
            "recommendations": unlabeled_imgs[:10], 
            "message": "No fine-tuned model found. Reverted to default database sequence."
        }
        
    try:
        from src.inference.pytorch_adapter import PyTorchModelAdapter
        # 实例化 PyTorch 推理器
        adapter = PyTorchModelAdapter(
            config, 
            model_path=best_pth, 
            backbone=config.get("models.local.pytorch.default_backbone", "resnet50"), 
            model_type="classification"
        )
        
        recommend_list = []
        for img in unlabeled_imgs:
            try:
                pred = adapter.predict_classification(img["local_path"])
                score = pred.get("confidence", 0.5)
                # 计算最迷惑值：越接近 0.5 越模糊
                uncertainty = 1.0 - abs(score - 0.5) * 2.0
                
                recommend_list.append({
                    "image": img,
                    "uncertainty": round(uncertainty, 4),
                    "label_suggest": pred.get("label", "")
                })
            except Exception:
                recommend_list.append({
                    "image": img,
                    "uncertainty": 0.5,
                    "label_suggest": ""
                })
                
        # 3. 按不确定度从高到低排序，返回前 10 张最急需标注的图像
        recommend_list.sort(key=lambda x: x["uncertainty"], reverse=True)
        return {
            "status": "success", 
            "recommendations": [item["image"] for item in recommend_list[:10]],
            "uncertainties": [item["uncertainty"] for item in recommend_list[:10]],
            "message": "Successfully generated suggestions using active learning uncertainty sampling."
        }
    except Exception as e:
        # 万一推理器载入失败，平滑降级，保障接口绝对不报错
        print(f"Active learning dynamic inference failed: {e}")
        return {
            "status": "success", 
            "recommendations": unlabeled_imgs[:10], 
            "message": f"Active learning degraded fallback: {str(e)}"
        }
