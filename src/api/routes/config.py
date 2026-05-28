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
