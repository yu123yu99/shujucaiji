from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel
from typing import Optional

from src.config.config_manager import ConfigManager

router = APIRouter()

# --- 请求数据模型 ---
class APISettings(BaseModel):
    openai_key: Optional[str] = None
    openai_url: Optional[str] = None
    openai_model: Optional[str] = None
    
    claude_key: Optional[str] = None
    claude_url: Optional[str] = None
    claude_model: Optional[str] = None
    
    domestic_key: Optional[str] = None
    domestic_url: Optional[str] = None
    domestic_model: Optional[str] = None

# --- 辅助方法 ---
def get_config(request: Request) -> ConfigManager:
    return request.app.state.config

# --- 接口实现 ---

@router.get("/config/api-settings")
async def get_api_settings(request: Request):
    """
    获取全局配置中各种 API 提供商的信息（API Key 进行遮蔽保护）
    """
    config = get_config(request)
    
    def mask_key(key: str) -> str:
        if not key or key.startswith("YOUR_"):
            return ""
        if len(key) <= 10:
            return "*" * len(key)
        return key[:6] + "*" * (len(key) - 10) + key[-4:]

    return {
        "openai": {
            "api_key": mask_key(config.get("models.api.openai.api_key", "")),
            "base_url": config.get("models.api.openai.base_url", ""),
            "model_name": config.get("models.api.openai.model_name", "")
        },
        "claude": {
            "api_key": mask_key(config.get("models.api.claude.api_key", "")),
            "base_url": config.get("models.api.claude.base_url", ""),
            "model_name": config.get("models.api.claude.model_name", "")
        },
        "domestic": {
            "api_key": mask_key(config.get("models.api.domestic.api_key", "")),
            "base_url": config.get("models.api.domestic.base_url", ""),
            "model_name": config.get("models.api.domestic.model_name", "")
        }
    }


@router.post("/config/api-settings")
async def save_api_settings(settings: APISettings, request: Request):
    """
    更新并持久化云端 API 的连接与密钥参数到 config.yaml
    """
    config = get_config(request)
    
    def should_update(new_val: Optional[str]) -> bool:
        if new_val is None:
            return False
        # 如果包含星号，代表是经过前端遮罩处理且用户并未做实质改动的旧Key，不覆盖写入
        if "*" in new_val:
            return False
        return True

    # OpenAI 写入
    if should_update(settings.openai_key):
        config.set("models.api.openai.api_key", settings.openai_key)
    if settings.openai_url is not None:
        config.set("models.api.openai.base_url", settings.openai_url)
    if settings.openai_model is not None:
        config.set("models.api.openai.model_name", settings.openai_model)
        
    # Claude 写入
    if should_update(settings.claude_key):
        config.set("models.api.claude.api_key", settings.claude_key)
    if settings.claude_url is not None:
        config.set("models.api.claude.base_url", settings.claude_url)
    if settings.claude_model is not None:
        config.set("models.api.claude.model_name", settings.claude_model)
        
    # Domestic 写入
    if should_update(settings.domestic_key):
        config.set("models.api.domestic.api_key", settings.domestic_key)
    if settings.domestic_url is not None:
        config.set("models.api.domestic.base_url", settings.domestic_url)
    if settings.domestic_model is not None:
        config.set("models.api.domestic.model_name", settings.domestic_model)

    try:
        config.save_api_keys()
        return {"status": "success", "message": "API settings updated and written to data/api_keys.yaml successfully."}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to persist configuration file: {str(e)}")


@router.post("/config/cleanup-preview")
async def cleanup_preview_cache(request: Request):
    """
    一键物理清除 data/processed/ 目录下由算子预览产生的所有临时 proc_ 图片与视频文件
    """
    import os
    import glob
    config = get_config(request)
    processed_dir = os.path.abspath(config.get("storage.processed_data_dir", "data/processed"))
    
    cleaned_count = 0
    if os.path.exists(processed_dir):
        pattern = os.path.join(processed_dir, "proc_*")
        for file_path in glob.glob(pattern):
            try:
                if os.path.isfile(file_path):
                    os.remove(file_path)
                    cleaned_count += 1
            except Exception as e:
                print(f"Failed to delete preview cache file {file_path}: {e}")
                
    return {
        "status": "success", 
        "cleaned_count": cleaned_count, 
        "message": f"Successfully deleted {cleaned_count} temporary preview files."
    }


@router.get("/config/calibration")
async def get_calibration(request: Request):
    """
    获取全局相机与雷达联合标定参数。
    """
    config = get_config(request)
    from src.db.db_manager import DBManager
    db = DBManager(config)
    
    import json
    val = db.get_system_status("camera_calibration")
    if val:
        try:
            return json.loads(val)
        except Exception:
            pass
            
    # 默认值
    T_x = config.get("calibration.T.x")
    T_y = config.get("calibration.T.y")
    T_z = config.get("calibration.T.z")
    K_fx = config.get("calibration.K.fx")
    K_fy = config.get("calibration.K.fy")
    K_cx = config.get("calibration.K.cx")
    K_cy = config.get("calibration.K.cy")
    ground_z = config.get("calibration.groundZ")

    return {
        "T": {
            "x": float(T_x if T_x is not None else config.get("calibration.T_x", 0.0)),
            "y": float(T_y if T_y is not None else config.get("calibration.T_y", 0.3)),
            "z": float(T_z if T_z is not None else config.get("calibration.T_z", -0.8))
        },
        "pitch": float(config.get("calibration.pitch", 12.0)),
        "K": {
            "fx": float(K_fx if K_fx is not None else config.get("calibration.K_fx", 520.0)),
            "fy": float(K_fy if K_fy is not None else config.get("calibration.K_fy", 520.0)),
            "cx": float(K_cx if K_cx is not None else config.get("calibration.K_cx", 320.0)),
            "cy": float(K_cy if K_cy is not None else config.get("calibration.K_cy", 240.0))
        },
        "groundZ": float(ground_z if ground_z is not None else config.get("calibration.ground_z", -1.5))
    }

class CalibrationSettings(BaseModel):
    T: dict
    pitch: float
    K: dict
    groundZ: float

@router.post("/config/calibration")
async def save_calibration(settings: CalibrationSettings, request: Request):
    """
    保存全局相机与雷达联合标定参数到共享数据库中，以便多计算节点间同步。
    """
    config = get_config(request)
    from src.db.db_manager import DBManager
    db = DBManager(config)
    
    import json
    data = {
        "T": settings.T,
        "pitch": settings.pitch,
        "K": settings.K,
        "groundZ": settings.groundZ
    }
    
    # 存入数据库
    db.set_system_status("camera_calibration", json.dumps(data))
    
    # 同时写入内存配置作为默认缓存
    config.set("calibration.T_x", settings.T.get("x", 0.0))
    config.set("calibration.T_y", settings.T.get("y", 0.3))
    config.set("calibration.T_z", settings.T.get("z", -0.8))
    config.set("calibration.pitch", settings.pitch)
    config.set("calibration.K_fx", settings.K.get("fx", 520.0))
    config.set("calibration.K_fy", settings.K.get("fy", 520.0))
    config.set("calibration.K_cx", settings.K.get("cx", 320.0))
    config.set("calibration.K_cy", settings.K.get("cy", 240.0))
    config.set("calibration.ground_z", settings.groundZ)
    
    return {"status": "success", "message": "标定参数已成功保存并同步到数据库。"}


@router.get("/celery/workers")
async def get_celery_workers(request: Request):
    """
    获取 Celery Worker 状态大盘数据。
    自动检测心跳超时并进行状态自动剔除与离线转换。
    """
    config = get_config(request)
    from src.db.db_manager import DBManager
    db = DBManager(config)
    
    import datetime
    now = datetime.datetime.utcnow()
    timeout = float(config.get("celery.heartbeat_timeout", 30.0))
    
    raw_workers = db.get_all_celery_workers()
    
    workers = []
    for w in raw_workers:
        # 心跳超时检测
        updated_at = w["updated_at"]
        elapsed = (now - updated_at).total_seconds()
        
        status = w["status"]
        if status == "online" and elapsed > timeout:
            status = "offline"
            # 自动将超时节点写入数据库为 offline，防止状态假冒
            db.set_system_status(f"celery_worker_status:{w['name']}", "offline")
            
        workers.append({
            "name": w["name"],
            "status": status,
            "updated_at": updated_at.strftime('%Y-%m-%d %H:%M:%S') if updated_at else "",
            "elapsed_seconds": round(elapsed, 1),
            "ip": w["name"].split("@")[-1] if "@" in w["name"] else "Unknown",
            "concurrency": int(config.get("celery.worker_prefetch_multiplier", 1)) # Prefetch 因子
        })
        
    return workers


@router.post("/celery/workers/cleanup")
async def cleanup_offline_workers(request: Request):
    """
    物理剔除不活跃/离线的 Worker 状态记录
    """
    config = get_config(request)
    from src.db.db_manager import DBManager
    db = DBManager(config)
    
    raw_workers = db.get_all_celery_workers()
    cleaned_count = 0
    
    import datetime
    now = datetime.datetime.utcnow()
    timeout = float(config.get("celery.heartbeat_timeout", 30.0))
    
    for w in raw_workers:
        updated_at = w["updated_at"]
        elapsed = (now - updated_at).total_seconds()
        
        # 如果是离线状态，或者 online 但超时，就物理清除
        if w["status"] == "offline" or elapsed > timeout:
            db.delete_system_status(f"celery_worker_status:{w['name']}")
            cleaned_count += 1
            
    return {"status": "success", "message": f"物理剔除了 {cleaned_count} 个离线 Worker 状态。"}
