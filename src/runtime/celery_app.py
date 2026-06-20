import os
import json
import time
import logging
from typing import Dict, Any, Optional
from src.runtime.dependencies import get_runtime_config, get_runtime_db

logger = logging.getLogger(__name__)


def _status_debug_enabled() -> bool:
    try:
        return bool(get_runtime_config().get("celery.debug_status_logging", False))
    except Exception:
        return False


def _status_debug(message: str, *args) -> None:
    if _status_debug_enabled():
        logger.debug(message, *args)


# 后端预标注进度状态共享物理缓存键名
PRELABEL_STATUS_KEY = "prelabel_status"
PRELABEL_TASK_ID_KEY = "current_prelabel_task_id"

def write_prelabel_status(status_dict: dict, task_id: Optional[str] = None):
    """跨进程与分布式节点的预标注进度更新，Redis-first 策略。降级时写入关系数据库。同时触发实时广播推送。"""
    status_dict["last_active_time"] = time.time()
    if task_id:
        current_id = read_current_prelabel_task_id()
        if current_id and current_id != task_id:
            return
        if "task_id" not in status_dict:
            status_dict["task_id"] = task_id

    # 整理进度事件报文
    progress_event = {
        "event": "prelabel_task_progress",
        "task_id": task_id or status_dict.get("task_id", ""),
        "status": status_dict.get("status", "idle"),
        "total_images": status_dict.get("total_images", 0),
        "processed_images": status_dict.get("processed_images", 0),
        "message": status_dict.get("message", ""),
        "error_count": status_dict.get("error_count", 0)
    }

    # 尝试本地进程内单例 WebSocket 广播 (降级单机模式)
    try:
        from src.api.websocket_manager import WebSocketConnectionManager
        ws_manager = WebSocketConnectionManager()
        ws_manager.broadcast_sync(progress_event)
    except Exception as ws_ex:
        logger.warning("Failed to broadcast prelabel status via local websocket: %s", ws_ex)

    from src.config.redis_client import get_redis_client
    r = get_redis_client()
    if r is not None:
        try:
            r.set("shujucaiji:prelabel_status", json.dumps(status_dict, ensure_ascii=False), ex=86400)

            # 发布至 Redis 频道 (Celery 多节点模式)
            r.publish("shujucaiji:task_progress", json.dumps(progress_event, ensure_ascii=False))
            return
        except Exception as e:
            logger.warning("Failed to write prelabel status to Redis (%s). Falling back to DB.", e)

    # 降级：写入关系数据库
    try:
        db = get_runtime_db()
        db.set_system_status(PRELABEL_STATUS_KEY, json.dumps(status_dict, ensure_ascii=False))
    except Exception as e:
        logger.error("Error writing prelabel status to database: %s", e)

def read_prelabel_status() -> dict:
    """跨进程与分布式节点的预标注进度读取，Redis-first 策略。降级时从关系数据库获取。"""
    from src.config.redis_client import get_redis_client
    r = get_redis_client()
    if r is not None:
        try:
            val = r.get("shujucaiji:prelabel_status")
            if val:
                return json.loads(val.decode("utf-8"))
        except Exception as e:
            logger.warning("Failed to read prelabel status from Redis (%s). Falling back to DB.", e)

    # 降级：从关系数据库读取
    try:
        db = get_runtime_db()
        val = db.get_system_status(PRELABEL_STATUS_KEY)
        if val:
            return json.loads(val)
    except Exception as e:
        logger.error("Error reading prelabel status from database: %s", e)

    return {
        "status": "idle",
        "total_images": 0,
        "processed_images": 0,
        "message": "System is idle.",
        "error_count": 0
    }

def write_current_prelabel_task_id(task_id: str):
    """跨进程与分布式节点的预标注任务ID写入，Redis-first 策略。降级时写入关系数据库。"""
    from src.config.redis_client import get_redis_client
    r = get_redis_client()
    if r is not None:
        try:
            r.set("shujucaiji:current_prelabel_task_id", task_id, ex=86400)
            return
        except Exception as e:
            logger.warning("Failed to write current_prelabel_task_id to Redis (%s). Falling back to DB.", e)

    try:
        db = get_runtime_db()
        db.set_system_status(PRELABEL_TASK_ID_KEY, task_id)
    except Exception as e:
        logger.error("Error writing current_prelabel_task_id to database: %s", e)

def read_current_prelabel_task_id() -> str:
    """跨进程与分布式节点的预标注任务ID读取，Redis-first 策略。降级时从关系数据库获取。"""
    from src.config.redis_client import get_redis_client
    r = get_redis_client()
    if r is not None:
        try:
            val = r.get("shujucaiji:current_prelabel_task_id")
            if val:
                return val.decode("utf-8")
        except Exception as e:
            logger.warning("Failed to read current_prelabel_task_id from Redis (%s). Falling back to DB.", e)

    try:
        db = get_runtime_db()
        val = db.get_system_status(PRELABEL_TASK_ID_KEY)
        if val:
            return val
    except Exception as e:
        logger.error("Error reading current_prelabel_task_id from database: %s", e)
    return ""

# --- Celery App 实例化 ---
try:
    _status_debug("Importing Celery.")
    from celery import Celery
    config = get_runtime_config()
    broker_url = config.get("celery.broker_url", "redis://127.0.0.1:6379/0")
    backend_url = config.get("celery.result_backend", "redis://127.0.0.1:6379/0")
    _status_debug("Celery broker configured: %s", broker_url)

    # 动态支持 Redis Sentinel 哨兵高可用拓扑解析
    transport_options = {}
    if broker_url.startswith("redis+sentinel://"):
        try:
            from urllib.parse import urlparse
            parsed = urlparse(broker_url)
            netloc = parsed.netloc
            sentinels = []
            for node in netloc.split(","):
                host_port = node.split(":")
                if len(host_port) == 2:
                    sentinels.append((host_port[0], int(host_port[1])))
                else:
                    sentinels.append((host_port[0], 26379))

            path_parts = [p for p in parsed.path.split("/") if p]
            master_name = path_parts[0] if path_parts else "mymaster"

            transport_options = {
                'master_name': master_name,
                'sentinels': sentinels
            }
        except Exception as parse_err:
            logger.warning("Failed to parse Redis Sentinel URL: %s", parse_err)

    _status_debug("Instantiating Celery app.")
    celery_app = Celery(
        "shujucaiji_tasks",
        broker=broker_url,
        backend=backend_url
    )
    _status_debug("Updating Celery configurations.")

    celery_app.conf.update(
        task_serializer="json",
        result_serializer="json",
        accept_content=["json"],
        timezone="Asia/Shanghai",
        enable_utc=True,
        task_ignore_result=config.get("celery.task_ignore_result", False),
        # 分布式可靠性及防积压假死加固参数
        task_acks_late=bool(config.get("celery.task_acks_late", True)),
        task_reject_on_worker_lost=bool(config.get("celery.task_reject_on_worker_lost", True)),
        worker_prefetch_multiplier=int(config.get("celery.worker_prefetch_multiplier", 1)),
        task_track_started=bool(config.get("celery.task_track_started", True)),
        broker_heartbeat=int(config.get("celery.broker_heartbeat", 10)),
        broker_transport_options=transport_options
    )
    logger.info("Celery app initialized successfully.")
except Exception as e:
    celery_app = None
    logger.warning("Failed to initialize Celery app: %s", e)


# --- Celery Worker 存活与心跳监测信号钩子 ---
try:
    from celery.signals import worker_ready, worker_shutdown

    def _normalize_worker_name(sender) -> str:
        hostname = getattr(sender, "hostname", None)
        if hostname:
            return str(hostname)
        return str(sender)

    @worker_ready.connect
    def on_worker_ready(sender, **kwargs):
        worker_name = _normalize_worker_name(sender)
        logger.info("Celery worker %s is ready/online.", worker_name)
        try:
            config = get_runtime_config()
            db = get_runtime_db()

            # 开启守护线程进行定时心跳，防止崩溃导致的状态孤岛
            import threading
            import time
            import json
            from src.runtime.telemetry import collect_system_telemetry

            def heartbeat_sender(worker_name):
                hb_db = get_runtime_db()
                interval = float(config.get("celery.heartbeat_interval", 5.0))

                while True:
                    try:
                        status_data = {
                            "status": "online",
                            **collect_system_telemetry(config),
                            "updated_at_ts": time.time()
                        }
                        # 定期发送在线心跳以刷新 updated_at 字段
                        hb_db.set_system_status(f"celery_worker_status:{worker_name}", json.dumps(status_data, ensure_ascii=False))
                    except Exception as err:
                        logger.warning("Failed to send heartbeat for worker %s: %s", worker_name, err)
                    time.sleep(interval)

            # 首次注册在线状态
            initial_status = {
                "status": "online",
                **collect_system_telemetry(config),
                "updated_at_ts": time.time()
            }
            db.set_system_status(f"celery_worker_status:{worker_name}", json.dumps(initial_status, ensure_ascii=False))

            t = threading.Thread(target=heartbeat_sender, args=(worker_name,), daemon=True)
            t.start()
        except Exception as e:
            logger.warning("Failed to log worker ready status and start heartbeat thread: %s", e)

    @worker_shutdown.connect
    def on_worker_shutdown(sender, **kwargs):
        worker_name = _normalize_worker_name(sender)
        logger.info("Celery worker %s is shutting down/offline.", worker_name)
        try:
            db = get_runtime_db()
            db.set_system_status(f"celery_worker_status:{worker_name}", "offline")
        except Exception as e:
            logger.warning("Failed to log worker shutdown status: %s", e)
except Exception as sig_err:
    logger.warning("Failed to register Celery signal callbacks: %s", sig_err)


# --- Celery 异步任务定义 ---
if celery_app is not None:
    @celery_app.task(name="tasks.run_storage_integrity_scan")
    def run_storage_integrity_scan_task(scan_id: str):
        from src.assets.storage_integrity import StorageIntegrityService

        config = get_runtime_config()
        db = get_runtime_db()
        return StorageIntegrityService(config, db).run_scan(scan_id)


if celery_app is not None:
    @celery_app.task(bind=True, name="tasks.run_celery_video_task")
    def run_celery_video_task(self, video_path: str, pipeline_configs: list, task_id: str):
        """
        在独立 Celery Worker 进程中执行的长生命周期视频预处理任务。
        """
        try:
            from src.processor.video_dispatcher import run_video_processing_logic
            run_video_processing_logic(video_path, pipeline_configs, task_id)
        except Exception as e:
            # 针对环境暂时性抖动执行自动重试，规避节点级偶发IO阻塞
            config = get_runtime_config()
            max_retries = int(config.get("celery.max_retries", 3))
            retry_delay = int(config.get("celery.retry_delay", 60))
            if self.request.retries < max_retries:
                logger.warning(
                    "Video task hit a retriable error. Retrying %s/%s in %ss. Error: %s",
                    self.request.retries + 1,
                    max_retries,
                    retry_delay,
                    e,
                )
                raise self.retry(exc=e, countdown=retry_delay, max_retries=max_retries)
            # 达到最大重试后，更新视频处理任务状态为失败
            try:
                db = get_runtime_db()
                db.update_video_task(task_id, status='failed', progress=100.0, message=f"Celery processing failed after retries: {e}")
            except Exception:
                pass
            raise e

if celery_app is not None:
    @celery_app.task(bind=True, name="tasks.run_celery_prelabel_task")
    def run_celery_prelabel_task(self, model_source: str, task_type: str, model_path: Optional[str], backbone: Optional[str], api_provider: Optional[str], confidence_threshold: float, task_id: Optional[str] = None):
        """
        在独立 Celery Worker 进程中执行的批量预标注任务。
        """
        from src.inference.prelabel_dispatcher import (
            AutoPrelabelRequest,
            get_prelabel_lock,
            run_auto_prelabel_task,
            validate_auto_prelabel_request,
        )

        config = get_runtime_config()
        db = get_runtime_db()

        # 1. 预标注任务独占锁，避免多个 Worker 重复消费同一批资产。
        prelabel_lock = get_prelabel_lock(config)
        if not prelabel_lock.acquire():
            write_prelabel_status({
                "status": "failed",
                "message": "Another prelabeling task is already running."
            }, task_id=task_id)
            return "lock_failed"

        task_released_lock = False
        try:
            req = AutoPrelabelRequest(
                model_source=model_source,
                task_type=task_type,
                model_path=model_path,
                backbone=backbone,
                api_provider=api_provider,
                confidence_threshold=confidence_threshold
            )
            validation_error = validate_auto_prelabel_request(req)
            if validation_error:
                write_prelabel_status({
                    "status": "failed",
                    "message": f"Pre-labeling failed: {validation_error}"
                }, task_id=task_id)
                return f"error: {validation_error}"

            run_auto_prelabel_task(
                config,
                db,
                req,
                prelabel_lock,
                celery_task_id=task_id,
            )
            task_released_lock = True
            return "success"
        except Exception as e:
            write_prelabel_status({
                "status": "failed",
                "message": f"Pre-labeling failed: {str(e)}"
            }, task_id=task_id)
            return f"error: {str(e)}"
        finally:
            if not task_released_lock:
                try:
                    prelabel_lock.release()
                except Exception:
                    pass
            try:
                db.Session.remove()
            except Exception:
                pass


if celery_app is not None:
    @celery_app.task(bind=True, name="tasks.run_prelabel_slice")
    def run_prelabel_slice(self, image_info_list: list, model_path: str, conf_threshold: float):
        """
        在独立 Celery Worker 进程中执行的分片预标注任务。
        image_info_list 结构为: [{"id": img_id, "path": img_path}, ...]
        """
        from src.inference.onnx_adapter import ONNXModelAdapter

        config = get_runtime_config()
        db = get_runtime_db()

        processed_count = 0
        error_count = 0

        try:
            adapter = ONNXModelAdapter(config, model_path, model_type="detection")

            batch_annotations = []
            for item in image_info_list:
                img_id = item["id"]
                img_path = item["path"]
                try:
                    detections = adapter.predict_detection(img_path)
                    anns = []
                    for det in detections:
                        if det.get("confidence", 0.0) >= conf_threshold:
                            anns.append({
                                "label": det["label"],
                                "box": det["box"],
                                "confidence": float(det["confidence"]),
                                "is_ai_prelabeled": 1
                            })
                    if anns:
                        batch_annotations.append({
                            "image_id": img_id,
                            "annotation_type": "detection",
                            "annotations": anns
                        })
                    processed_count += 1
                except Exception as pred_err:
                    error_count += 1
                    logger.warning("Frame inference failed for image ID %s: %s", img_id, pred_err)

            if batch_annotations:
                db.save_annotations_batch(batch_annotations)

            return {
                "status": "success",
                "processed_count": processed_count,
                "error_count": error_count
            }
        except Exception as e:
            logger.error("Prelabel slice task failed: %s", e)
            return {
                "status": "failed",
                "error": str(e)
            }
        finally:
            try:
                db.Session.remove()
            except Exception:
                pass
