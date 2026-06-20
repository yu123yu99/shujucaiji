import os
import json
import socket
import threading
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlparse
from typing import Any, Dict, List

from src.config.config_manager import ConfigManager
from src.db.db_manager import DBManager
from src.runtime.dependencies import get_runtime_config, get_runtime_db

def get_runs_dir() -> str:
    """从全局配置读取运行状态目录，杜绝硬编码"""
    config = get_runtime_config()
    return config.get("storage.runs_dir")

def write_video_status(task_id: str, status_dict: dict) -> None:
    """
    跨多进程与多线程的视频处理状态缓存更新，Redis-first 策略。
    同时同步写入 SQL 数据库，实现持久化资产备份。
    新增：触发本地 WebSocket 长连接实时广播与 Redis Task Progress 高速订阅发布。
    """
    # 0. 整理任务进度事件报文
    progress_event = {
        "event": "video_task_progress",
        "task_id": task_id,
        "status": status_dict.get("status", "processing"),
        "progress": status_dict.get("progress", 0.0),
        "message": status_dict.get("message", ""),
        "processed_video_path": status_dict.get("processed_video_path", "")
    }

    # 1. 同步更新至数据库做长生命周期持久化
    try:
        db = get_runtime_db()
        db.update_video_task(
            task_id=task_id,
            status=status_dict.get("status", "processing"),
            progress=status_dict.get("progress", 0.0),
            message=status_dict.get("message", ""),
            processed_path=status_dict.get("processed_video_path")
        )
    except Exception as db_err:
        print(f"Warning: Failed to write video status to Database ({db_err})")

    # 1.5 触发本地进程内单例 WebSocket 广播 (降级单机/本地线程池模式)
    try:
        from src.api.websocket_manager import WebSocketConnectionManager
        ws_manager = WebSocketConnectionManager()
        ws_manager.broadcast_sync(progress_event)
    except Exception as ws_ex:
        print(f"Warning: Failed to broadcast video status via local websocket: {ws_ex}")

    # 2. Redis 高速读写缓存及频道发布 (Celery 多节点模式)
    from src.config.redis_client import get_redis_client
    r = get_redis_client()
    if r is not None:
        try:
            expire_seconds = int(get_runtime_config().get("storage.cleanup.temp_upload_max_age_seconds"))
            r.set(f"shujucaiji:video_status:{task_id}", json.dumps(status_dict, ensure_ascii=False), ex=expire_seconds)

            # 发布至 Redis 频道
            r.publish("shujucaiji:task_progress", json.dumps(progress_event, ensure_ascii=False))
            return
        except Exception as e:
            print(f"Warning: Failed to write video status for {task_id} to Redis/Publish ({e}). Falling back to local file...")

    # 3. 本地临时 JSON 文件缓冲降级
    runs_dir = get_runs_dir()
    status_file = os.path.join(runs_dir, f"video_status_{task_id}.json")
    os.makedirs(runs_dir, exist_ok=True)
    try:
        temp_file = status_file + ".tmp"
        with open(temp_file, "w", encoding="utf-8") as f:
            json.dump(status_dict, f, ensure_ascii=False, indent=2)
        if os.path.exists(status_file):
            os.remove(status_file)
        os.rename(temp_file, status_file)
    except Exception as e:
        print(f"Error writing video status file for task {task_id}: {e}")

def read_video_status(task_id: str) -> dict:
    """跨多进程或线程读取视频处理进度，Redis-first 策略"""
    # 1. 优先读取 Redis 缓存
    from src.config.redis_client import get_redis_client
    r = get_redis_client()
    if r is not None:
        try:
            val = r.get(f"shujucaiji:video_status:{task_id}")
            if val:
                return json.loads(val.decode("utf-8"))
        except Exception as e:
            print(f"Warning: Failed to read video status for {task_id} from Redis ({e}). Falling back to local file...")

    # 2. 降级读取本地 JSON 缓存
    runs_dir = get_runs_dir()
    status_file = os.path.join(runs_dir, f"video_status_{task_id}.json")
    if os.path.exists(status_file):
        try:
            with open(status_file, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass

    # 3. 终极降级读取：从关系数据库持久化大盘中读取历史任务状态，规避缓存丢失问题
    try:
        db = get_runtime_db()
        db_task = db.get_video_task_by_id(task_id)
        if db_task:
            return {
                "status": db_task.get("status", "processing"),
                "progress": float(db_task.get("progress", 0.0)),
                "processed_frames": 0,
                "total_frames": 0,
                "message": db_task.get("message", ""),
                "processed_video_path": db_task.get("processed_video_path", "")
            }
    except Exception as db_read_err:
        print(f"Warning: Failed to query video task status from Database ({db_read_err})")

    return {
        "status": "not_found",
        "progress": 0.0,
        "processed_frames": 0,
        "total_frames": 0,
        "message": "Task not found.",
        "processed_video_path": ""
    }

def is_redis_available(broker_url: str) -> bool:
    """自动检测 Redis MQ 是否可用"""
    try:
        parsed = urlparse(broker_url)
        if parsed.scheme == "redis+sentinel":
            first_node = parsed.netloc.split(",", 1)[0]
            host, port_text = first_node.rsplit(":", 1) if ":" in first_node else (first_node, "26379")
            port = int(port_text)
        else:
            host = parsed.hostname or "127.0.0.1"
            port = parsed.port or 6379
        s = socket.create_connection((host, port), timeout=1.0)
        s.close()
        return True
    except Exception:
        return False

def run_video_processing_logic(video_path: str, pipeline_configs: list, task_id: str) -> None:
    """
    视频处理的真正底层引擎逻辑，供本地守护线程或 Celery Worker 共享调用。
    在处理结束时强力加固清理数据库 Session 连接，消除数据库资源泄漏。
    """
    from src.processor.pipeline import ImageProcessingPipeline
    from src.processor.video_processor import VideoProcessor

    config = get_runtime_config()
    db = get_runtime_db()

    write_video_status(task_id, {
        "status": "processing",
        "progress": 0.0,
        "processed_frames": 0,
        "total_frames": 0,
        "message": "Task scheduled. Initializing video pipeline...",
        "processed_video_path": ""
    })

    try:
        # 1. 组装预处理管道
        # 自适应识别并支持 DAG 拓扑管道或传统链式预处理管道
        is_dag = False
        if pipeline_configs and isinstance(pipeline_configs, list):
            is_dag = any(isinstance(item, dict) and "id" in item for item in pipeline_configs)

        if is_dag:
            from src.processor.pipeline import DAGImageProcessingPipeline
            pipeline = DAGImageProcessingPipeline.from_dag_config(config, pipeline_configs, db=db)
        else:
            from src.processor.pipeline import ImageProcessingPipeline
            pipeline = ImageProcessingPipeline.from_config_list(config, pipeline_configs, db=db)

        # 2. 确定输出视频保存目录及路径
        processed_dir = config.get("storage.processed_data_dir")
        os.makedirs(processed_dir, exist_ok=True)

        output_prefix = config.get("processors.video_processing.output_prefix")
        filename = os.path.basename(video_path)
        output_path = os.path.join(processed_dir, f"{output_prefix}{filename}")

        # 3. 本地降级运行模式下的视频规格防御性校验
        max_pixels = int(config.get("processors.video_processing.local_max_total_pixels"))
        adaptive_fps_step = 1

        try:
            import cv2
            cap = cv2.VideoCapture(video_path)
            if cap.isOpened():
                w = cap.get(cv2.CAP_PROP_FRAME_WIDTH)
                h = cap.get(cv2.CAP_PROP_FRAME_HEIGHT)
                frames = cap.get(cv2.CAP_PROP_FRAME_COUNT)
                total_px = w * h * frames
                cap.release()

                # 若视频超限，则自适应设置跳帧抽稀步长以降低本地 CPU 与 IO 瓶颈，防系统饥饿
                if total_px > max_pixels:
                    adaptive_fps_step = int(config.get("processors.video_processing.local_adaptive_fps_step"))
                    print(f"[VideoDispatcher Warning] Video total pixels ({total_px:.0f}) exceeds local limit ({max_pixels}). Applying local adaptive FPS skipping step: {adaptive_fps_step} to avoid thread starvation.")
        except Exception as cv_err:
            print(f"Warning: Failed to pre-verify video dimensions: {cv_err}")

        # 4. 定义进度更新回调
        def on_progress(current: int, total: int):
            # 将进度转化为百分比形式
            progress = round((current / total) * 100, 2) if total > 0 else 0.0
            write_video_status(task_id, {
                "status": "processing",
                "progress": progress,
                "processed_frames": current,
                "total_frames": total,
                "message": f"Processing frame {current}/{total} ({progress}%)" + (f" [Skipping Step: {adaptive_fps_step}]" if adaptive_fps_step > 1 else ""),
                "processed_video_path": ""
            })

        # 5. 执行视频处理
        video_proc = VideoProcessor(config)
        video_proc.process_video(video_path, pipeline, output_path, on_progress=on_progress, adaptive_fps_step=adaptive_fps_step)

        # 5. 更新成功状态
        write_video_status(task_id, {
            "status": "completed",
            "progress": 100.0,
            "processed_frames": 0,
            "total_frames": 0,
            "message": "Video processing completed successfully.",
            "processed_video_path": output_path
        })

    except Exception as e:
        write_video_status(task_id, {
            "status": "failed",
            "progress": 0.0,
            "processed_frames": 0,
            "total_frames": 0,
            "message": f"Video processing failed: {str(e)}",
            "processed_video_path": ""
        })
    finally:
        try:
            # 物理级闭合数据库连接会话，防止 SQLite 文件句柄未被及时释放导致的并发锁死
            db.Session.remove()
        except Exception:
            pass

class VideoTaskDispatcher:
    """
    视频数据异步预处理任务分发器。
    结合 Celery 异步队列及本地线程池的双通道降级分发，消除对 Redis 服务的单一强依赖。
    符合开闭原则（OCP）与依赖倒置原则（DIP）。
    """
    _executor = None
    _executor_lock = threading.Lock()
    _local_task_semaphore = None

    def __init__(self, config_manager: ConfigManager):
        self.config = config_manager
        self.broker_url = self.config.get("celery.broker_url")

    @classmethod
    def get_executor(cls, config: ConfigManager) -> ThreadPoolExecutor:
        """懒加载并共享全局唯一的本地降级任务线程池"""
        if cls._executor is not None:
            return cls._executor
        with cls._executor_lock:
            if cls._executor is None:
                max_workers = int(config.get("processors.video_processing.max_workers"))
                cls._executor = ThreadPoolExecutor(
                    max_workers=max_workers,
                    thread_name_prefix="LocalVideoWorker"
                )
            return cls._executor

    def dispatch(self, video_path: str, pipeline_configs: list, task_id: str) -> str:
        """
        分发异步视频预处理任务。

        Args:
            video_path (str): 输入视频文件的本地路径
            pipeline_configs (list): 需要被应用于视频的预处理 Pipeline 配置
            task_id (str): 分配给当前任务的唯一 UUID

        Returns:
            str: "celery" 代表使用外置 Celery worker 执行，"local" 代表本地常驻后台守护线程执行
        """
        from fastapi import HTTPException

        # 1. 物理写入数据库记录，做长生命周期持久化
        try:
            db = DBManager(self.config)
            db.add_video_task(task_id, video_path)
        except Exception as db_err:
            print(f"Warning: Failed to insert video task record to DB ({db_err})")

        # 2. 写入排期中高速缓存初始状态，避免并发查询竞态异常
        write_video_status(task_id, {
            "status": "processing",
            "progress": 0.0,
            "processed_frames": 0,
            "total_frames": 0,
            "message": "Task queued. Starting processing...",
            "processed_video_path": ""
        })

        use_celery = is_redis_available(self.broker_url)

        if use_celery:
            try:
                # 动态导入，防止本地环境中 Celery 相关依赖未完全拉起导致的引用问题
                from src.runtime.celery_app import run_celery_video_task
                task = run_celery_video_task.delay(video_path, pipeline_configs, task_id)
                print(f"Video task {task_id} dispatched to Celery. Celery ID: {task.id}")
                return "celery"
            except Exception as e:
                print(f"Warning: Failed to dispatch video task to Celery ({e}). Falling back to local thread...")

        # 本地降级运行模式下，引入物理限流防爆机制
        cls = self.__class__
        if cls._local_task_semaphore is None:
            with cls._executor_lock:
                if cls._local_task_semaphore is None:
                    max_workers = int(self.config.get("processors.video_processing.max_workers", 4))
                    max_local_queue = int(self.config.get("processors.video_processing.max_local_queue", max_workers + 4))
                    cls._local_task_semaphore = threading.Semaphore(max_local_queue)

        # 尝试非阻塞获取信号量，防止本地任务过度堆积
        acquired = cls._local_task_semaphore.acquire(blocking=False)
        if not acquired:
            write_video_status(task_id, {
                "status": "failed",
                "progress": 0.0,
                "processed_frames": 0,
                "total_frames": 0,
                "message": "Local task queue is full. Request rate-limited.",
                "processed_video_path": ""
            })
            raise HTTPException(
                status_code=429,
                detail="Local task queue is full. Please try again later or spawn Celery workers."
            )

        # 降级分发，以线程池本地拉起异步视频预处理
        executor = self.get_executor(self.config)
        
        def on_task_complete(future):
            cls._local_task_semaphore.release()
            
        try:
            future = executor.submit(
                run_video_processing_logic,
                video_path,
                pipeline_configs,
                task_id
            )
            future.add_done_callback(on_task_complete)
        except Exception as submit_err:
            cls._local_task_semaphore.release()
            raise submit_err

        print(f"Video task {task_id} dispatched to local backend thread pool.")
        return "local"
