from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from typing import Optional

from src.api.dependencies import get_config, get_db
from src.config.model_roles import get_public_model_roles
from src.crawler.credential_profiles import (
    CrawlerCredentialProfileError,
    list_public_crawler_credential_profiles,
)
from src.crawler.site_profiles import CrawlerSiteProfileError, list_public_crawler_profiles
from src.security.auth import require_admin_access

router = APIRouter()


def _provider_is_configured(config, provider: str) -> bool:
    api_key = str(config.get(f"models.api.{provider}.api_key") or "").strip()
    return bool(api_key and not api_key.startswith("YOUR_"))


def _decode_worker_telemetry(raw_status: str) -> dict:
    metrics = {
        "status": raw_status,
        "cpu": None,
        "ram_used": None,
        "ram_total": None,
        "gpu": None,
        "vram_used": None,
        "vram_total": None,
        "fps": None,
    }
    if not raw_status.startswith("{"):
        return metrics

    try:
        import json

        payload = json.loads(raw_status)
    except (TypeError, ValueError):
        return metrics

    metrics["status"] = payload.get("status", "online")
    for key in metrics.keys() - {"status"}:
        metrics[key] = payload.get(key)
    return metrics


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


class StorageIntegrityCleanupRequest(BaseModel):
    confirm: bool = False

# --- 接口实现 ---

@router.get("/config/model-roles")
async def get_model_roles(request: Request):
    """
    Return safe, read-only model role metadata for frontend defaults.
    """
    try:
        return get_public_model_roles(get_config(request))
    except ValueError as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.get("/config/crawler-profiles")
async def get_crawler_profiles(request: Request):
    """
    Return safe crawler profile metadata for the frontend selector.
    """
    try:
        return list_public_crawler_profiles(get_config(request), get_db(request))
    except CrawlerSiteProfileError as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.get("/config/crawler-credential-profiles")
async def get_crawler_credential_profiles(request: Request):
    """
    Return crawler credential profile metadata without secret values or env names.
    """
    try:
        return list_public_crawler_credential_profiles(get_config(request))
    except CrawlerCredentialProfileError as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.get("/config/api-settings", dependencies=[Depends(require_admin_access)])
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


@router.post("/config/api-settings", dependencies=[Depends(require_admin_access)])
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


@router.post("/config/cleanup-preview", dependencies=[Depends(require_admin_access)])
async def cleanup_preview_cache(request: Request):
    """
    一键物理清除 data/processed/ 目录下由算子预览产生的所有临时 proc_ 图片与视频文件
    """
    import os
    import glob
    from src.storage.quarantine import QuarantineManager

    config = get_config(request)
    processed_dir = os.path.abspath(config.get("storage.processed_data_dir", "data/processed"))
    quarantine = QuarantineManager(config)

    cleaned_count = 0
    if os.path.exists(processed_dir):
        pattern = os.path.join(processed_dir, "proc_*")
        for file_path in glob.glob(pattern):
            try:
                if os.path.isfile(file_path):
                    quarantine.quarantine(file_path, reason="manual_preview_cleanup")
                    cleaned_count += 1
            except Exception as e:
                print(f"Failed to delete preview cache file {file_path}: {e}")

    return {
        "status": "success",
        "cleaned_count": cleaned_count,
        "message": f"Successfully deleted {cleaned_count} temporary preview files."
    }


@router.get("/storage/integrity/missing-images")
async def scan_missing_image_records(request: Request):
    """
    Scan image records whose database local_path no longer exists on disk.
    """
    from src.checker.storage_integrity import StorageIntegrityChecker

    config = get_config(request)
    db = get_db(request)
    checker = StorageIntegrityChecker(config, db)
    return checker.scan_missing_image_records()


@router.post("/storage/integrity/cleanup-missing-images", dependencies=[Depends(require_admin_access)])
async def cleanup_missing_image_records(req: StorageIntegrityCleanupRequest, request: Request):
    """
    Delete missing-file image records and their dependent annotations after explicit confirmation.
    """
    from src.checker.storage_integrity import StorageIntegrityChecker

    config = get_config(request)
    db = get_db(request)
    checker = StorageIntegrityChecker(config, db)

    if not req.confirm:
        report = checker.scan_missing_image_records()
        return {
            **report,
            "status": "confirmation_required",
            "message": "Set confirm=true to delete missing-file image records.",
        }

    return checker.cleanup_missing_image_records()


@router.get("/storage/integrity/missing-videos")
async def scan_missing_video_records(request: Request):
    """Scan video tasks whose source or completed output file is missing."""
    from src.checker.storage_integrity import StorageIntegrityChecker

    checker = StorageIntegrityChecker(get_config(request), get_db(request))
    return checker.scan_missing_video_records()


@router.post("/storage/integrity/cleanup-missing-videos", dependencies=[Depends(require_admin_access)])
async def cleanup_missing_video_records(req: StorageIntegrityCleanupRequest, request: Request):
    """Repair or remove inconsistent video tasks after explicit confirmation."""
    from src.checker.storage_integrity import StorageIntegrityChecker

    checker = StorageIntegrityChecker(get_config(request), get_db(request))
    if not req.confirm:
        report = checker.scan_missing_video_records()
        return {
            **report,
            "status": "confirmation_required",
            "message": "Set confirm=true to repair missing-file video task records.",
        }
    return checker.cleanup_missing_video_records()


@router.get("/config/calibration")
async def get_calibration(request: Request):
    """
    获取全局相机与雷达联合标定参数。
    """
    config = get_config(request)
    db = get_db(request)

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
            "x": float(T_x if T_x is not None else 0.0),
            "y": float(T_y if T_y is not None else 0.3),
            "z": float(T_z if T_z is not None else -0.8)
        },
        "pitch": float(config.get("calibration.pitch", 12.0)),
        "K": {
            "fx": float(K_fx if K_fx is not None else 520.0),
            "fy": float(K_fy if K_fy is not None else 520.0),
            "cx": float(K_cx if K_cx is not None else 320.0),
            "cy": float(K_cy if K_cy is not None else 240.0)
        },
        "groundZ": float(ground_z if ground_z is not None else -1.5)
    }

class CalibrationSettings(BaseModel):
    T: dict
    pitch: float
    K: dict
    groundZ: float

@router.post("/config/calibration")
async def save_calibration(settings: CalibrationSettings, request: Request):
    """
    保存全局相机与雷达联合标定参数到共享数据库中，以便多计算节点间同步，并物理写入 config.yaml 文件。
    """
    config = get_config(request)
    db = get_db(request)

    import json
    data = {
        "T": settings.T,
        "pitch": settings.pitch,
        "K": settings.K,
        "groundZ": settings.groundZ
    }

    # 存入数据库
    db.set_system_status("camera_calibration", json.dumps(data))

    # 同时写入内存配置并持久化落盘写入 config.yaml
    config.set("calibration.T.x", settings.T.get("x", 0.0))
    config.set("calibration.T.y", settings.T.get("y", 0.3))
    config.set("calibration.T.z", settings.T.get("z", -0.8))
    config.set("calibration.pitch", settings.pitch)
    config.set("calibration.K.fx", settings.K.get("fx", 520.0))
    config.set("calibration.K.fy", settings.K.get("fy", 520.0))
    config.set("calibration.K.cx", settings.K.get("cx", 320.0))
    config.set("calibration.K.cy", settings.K.get("cy", 240.0))
    config.set("calibration.groundZ", settings.groundZ)

    try:
        config.save_config()
        return {"status": "success", "message": "标定参数已成功保存并物理写入 config.yaml。"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to persist configuration file: {str(e)}")


@router.get("/celery/workers")
async def get_celery_workers(request: Request):
    """
    获取 Celery Worker 状态大盘数据。
    自动检测心跳超时并进行状态自动剔除与离线转换。
    """
    config = get_config(request)
    db = get_db(request)

    import datetime
    now = datetime.datetime.utcnow()
    timeout = float(config.get("celery.heartbeat_timeout", 30.0))

    raw_workers = db.get_all_celery_workers()

    workers = []
    for w in raw_workers:
        updated_at = w["updated_at"]
        elapsed = (now - updated_at).total_seconds()

        telemetry = _decode_worker_telemetry(w["status"])
        status = telemetry["status"]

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
            "concurrency": int(config.get("celery.worker_prefetch_multiplier", 1)), # Prefetch 因子
            "cpu": telemetry["cpu"],
            "ram_used": telemetry["ram_used"],
            "ram_total": telemetry["ram_total"],
            "gpu": telemetry["gpu"],
            "vram_used": telemetry["vram_used"],
            "vram_total": telemetry["vram_total"],
            "fps": telemetry["fps"]
        })

    return workers


@router.get("/celery/workers/sse")
async def celery_workers_sse(request: Request):
    """
    通过 Server-Sent Events (SSE) 向前端实时推送 Celery Worker 负载与心跳大盘数据
    """
    config = get_config(request)
    db = get_db(request)

    import asyncio
    import datetime
    async def event_generator():
        while True:
            now = datetime.datetime.utcnow()
            timeout = float(config.get("celery.heartbeat_timeout", 30.0))
            raw_workers = db.get_all_celery_workers()

            workers = []
            for w in raw_workers:
                updated_at = w.get("updated_at")
                if not updated_at:
                    continue
                elapsed = (now - updated_at).total_seconds()

                telemetry = _decode_worker_telemetry(w["status"])
                status = telemetry["status"]
                if status == "online" and elapsed > timeout:
                    status = "offline"
                    db.set_system_status(f"celery_worker_status:{w['name']}", "offline")

                workers.append({
                    "name": w["name"],
                    "status": status,
                    "updated_at": updated_at.strftime('%Y-%m-%d %H:%M:%S') if updated_at else "",
                    "elapsed_seconds": round(elapsed, 1),
                    "ip": w["name"].split("@")[-1] if "@" in w["name"] else "Unknown",
                    "concurrency": int(config.get("celery.worker_prefetch_multiplier", 1)),
                    "cpu": telemetry["cpu"],
                    "ram_used": telemetry["ram_used"],
                    "ram_total": telemetry["ram_total"],
                    "gpu": telemetry["gpu"],
                    "vram_used": telemetry["vram_used"],
                    "vram_total": telemetry["vram_total"],
                    "fps": telemetry["fps"]
                })

            yield f"data: {json.dumps(workers, ensure_ascii=False)}\n\n"
            await asyncio.sleep(1.0)

    return StreamingResponse(event_generator(), media_type="text/event-stream")


@router.post("/celery/workers/cleanup", dependencies=[Depends(require_admin_access)])
async def cleanup_offline_workers(request: Request):
    """
    物理剔除不活跃/离线的 Worker 状态记录
    """
    config = get_config(request)
    db = get_db(request)

    raw_workers = db.get_all_celery_workers()
    cleaned_count = 0

    import datetime
    now = datetime.datetime.utcnow()
    timeout = float(config.get("celery.heartbeat_timeout", 30.0))

    for w in raw_workers:
        updated_at = w.get("updated_at")
        if not updated_at:
            continue
        elapsed = (now - updated_at).total_seconds()

        # 如果是离线状态，或者 online 但超时，就物理清除
        if w["status"] == "offline" or elapsed > timeout:
            db.delete_system_status(f"celery_worker_status:{w['name']}")
            cleaned_count += 1

    return {"status": "success", "message": f"物理剔除了 {cleaned_count} 个离线 Worker 状态。"}


@router.get("/config/system-status")
async def get_system_health_status(request: Request):
    """
    获取全局系统底座与高精算法算子、三方API熔断网关大盘状态，新增 Redis 与 Celery 连通状态遥测
    """
    import time
    from src.api.rate_limiter import circuit_breakers
    from src.config.redis_client import is_physical_redis_connected
    from src.config.runtime_preflight import RuntimeEnvironmentPreflightService

    config = get_config(request)
    runtime_environment = RuntimeEnvironmentPreflightService(config).evaluate_safe()
    cb_status = {}
    for name, cb in circuit_breakers.items():
        configured = _provider_is_configured(config, name)
        cb_status[name] = {
            "configured": configured,
            "state": cb.state if configured else "DISABLED",
            "failure_count": cb.failure_count,
            "last_failure_time": cb.last_failure_time,
            "cooling_remaining": round(max(0.0, float(config.get("models.api.rate_limit.circuit_timeout", 60.0)) - (time.time() - cb.last_failure_time)), 1) if configured and cb.state == "OPEN" else 0.0
        }

    rate_limit_enabled = config.get("server.rate_limit.enabled", True)
    requests_per_minute_common = config.get("server.rate_limit.requests_per_minute_common", 60)
    requests_per_minute_heavy = config.get("server.rate_limit.requests_per_minute_heavy", 5)

    # 动态检测 Redis 物理连通性
    redis_connected = False
    try:
        redis_connected = is_physical_redis_connected()
    except Exception:
        pass

    # 动态分析 Celery Worker 存活状态
    celery_active = False
    celery_workers_count = 0
    if redis_connected:
        try:
            db = get_db(request)
            raw_workers = db.get_all_celery_workers()

            import datetime
            now = datetime.datetime.utcnow()
            timeout = float(config.get("celery.heartbeat_timeout", 30.0))

            for w in raw_workers:
                updated_at = w.get("updated_at")
                if updated_at:
                    elapsed = (now - updated_at).total_seconds()
                    # 状态正常且未超时判定为活跃在线节点
                    status_str = w.get("status", "")
                    if "offline" not in status_str and elapsed <= timeout:
                        celery_workers_count += 1
            if celery_workers_count > 0:
                celery_active = True
        except Exception:
            pass

    return {
        "rate_limiter": {
            "enabled": rate_limit_enabled,
            "requests_per_minute_common": requests_per_minute_common,
            "requests_per_minute_heavy": requests_per_minute_heavy
        },
        "circuit_breakers": cb_status,
        "redis_connected": redis_connected,
        "celery_active": celery_active,
        "celery_workers_count": celery_workers_count,
        "worker_start_command": config.get("celery.worker_start_command"),
        "runtime_environment": runtime_environment,
    }


class ProcessorSettings(BaseModel):
    binarization_threshold: int
    dehazing_omega: float
    dehazing_tmin: float

@router.get("/config/processors")
async def get_processor_settings(request: Request):
    """
    获取全局配置中的图像处理算子默认参数
    """
    config = get_config(request)
    return {
        "binarization_threshold": int(config.get("processors.binarization.default_threshold", 127)),
        "dehazing_omega": float(config.get("processors.dehazing.default_omega", 0.95)),
        "dehazing_tmin": float(config.get("processors.dehazing.default_tmin", 0.1))
    }

@router.post("/config/processors")
async def save_processor_settings(settings: ProcessorSettings, request: Request):
    """
    更新并持久化图像处理衍生算子链的默认参数至 config.yaml
    """
    config = get_config(request)
    config.set("processors.binarization.default_threshold", settings.binarization_threshold)
    config.set("processors.dehazing.default_omega", settings.dehazing_omega)
    config.set("processors.dehazing.default_tmin", settings.dehazing_tmin)

    try:
        config.save_config()
        return {"status": "success", "message": "Image processor parameters applied globally and written to config.yaml successfully."}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to persist configuration file: {str(e)}")


class ActiveLearningSettings(BaseModel):
    diversity_weight: float
    entropy_weight: float
    similarity_filter_threshold: float
    max_candidates: int

@router.post("/config/active-learning")
async def save_active_learning_settings(settings: ActiveLearningSettings, request: Request):
    """
    保存主动学习（Active Learning）全局参数并物理持久化写入 config.yaml 文件。
    """
    config = get_config(request)
    config.set("active_learning.diversity_weight", settings.diversity_weight)
    config.set("active_learning.entropy_weight", settings.entropy_weight)
    config.set("active_learning.similarity_filter_threshold", settings.similarity_filter_threshold)
    config.set("active_learning.max_candidates", settings.max_candidates)

    try:
        config.save_config()
        return {"status": "success", "message": "主动学习配置已成功物理保存到 config.yaml。"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to persist active learning configuration: {str(e)}")
