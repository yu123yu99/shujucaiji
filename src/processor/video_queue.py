import os
import queue
import threading
import time
import uuid
import cv2
import numpy as np
from typing import List, Dict, Any, Optional
from src.config.config_manager import ConfigManager
from src.config.model_roles import (
    MODEL_ROLE_VIDEO_FRAME_PRELABEL,
    MODEL_SOURCE_ONNX,
    ModelRoleSpec,
    get_model_role,
)
from src.db.db_manager import DBManager
from src.inference.onnx_adapter import ONNXModelAdapter
from src.processor.quality_filter import ImageQualityFilter
from src.inference.api_adapter import APIModelAdapter
from src.runtime.queue_health import is_redis_available
import json

# 全局任务状态字典
import_tasks_status: Dict[str, Dict[str, Any]] = {}


def _load_video_prelabel_role(config: Optional[ConfigManager]) -> Optional[ModelRoleSpec]:
    if config is None:
        return None
    role = get_model_role(config, MODEL_ROLE_VIDEO_FRAME_PRELABEL)
    if role.model_source != MODEL_SOURCE_ONNX:
        raise ValueError(
            f"Video frame pre-labeling currently supports '{MODEL_SOURCE_ONNX}' model roles, "
            f"got '{role.model_source}'."
        )
    return role

class VideoImportQueueManager:
    _instance = None
    _lock = threading.Lock()

    def __new__(cls, *args, **kwargs):
        with cls._lock:
            if not cls._instance:
                cls._instance = super(VideoImportQueueManager, cls).__new__(cls)
                cls._instance._initialized = False
            return cls._instance

    def __init__(self, config: Optional[ConfigManager] = None, db: Optional[DBManager] = None):
        if self._initialized:
            return
        self.config = config
        self.db = db
        self.task_queue = queue.Queue()
        self.worker_thread = threading.Thread(target=self._worker_loop, daemon=True)
        self.worker_thread.start()
        self._initialized = True

    def enqueue_task(
        self,
        video_path: str,
        sample_rate: float,
        method: str,
        motion_threshold: float,
        raw_dir: str,
        max_extract_limit: int,
        auto_prelabel: bool = True,
        scene_threshold: float = 0.5,
        auto_caption: bool = False,
        auto_vqa: bool = False,
        vqa_question: Optional[str] = None
    ) -> str:
        task_id = str(uuid.uuid4())
        import_tasks_status[task_id] = {
            "task_id": task_id,
            "status": "pending",
            "progress": 0.0,
            "extracted_count": 0,
            "message": "任务已排队，等待守护线程调度..."
        }
        self.task_queue.put({
            "task_id": task_id,
            "video_path": video_path,
            "sample_rate": sample_rate,
            "method": method,
            "motion_threshold": motion_threshold,
            "raw_dir": raw_dir,
            "max_extract_limit": max_extract_limit,
            "auto_prelabel": auto_prelabel,
            "scene_threshold": scene_threshold,
            "auto_caption": auto_caption,
            "auto_vqa": auto_vqa,
            "vqa_question": vqa_question
        })
        return task_id

    def _worker_loop(self):
        while True:
            try:
                task = self.task_queue.get()
                self._process_task(task)
                self.task_queue.task_done()
            except Exception as e:
                print(f"[Video Queue] Worker loop error: {e}")
                time.sleep(1)

    def _process_task(self, task: Dict[str, Any]):
        task_id = task["task_id"]
        video_path = task["video_path"]
        sample_rate = task["sample_rate"]
        method = task["method"]
        motion_threshold = task["motion_threshold"]
        raw_dir = task["raw_dir"]
        max_extract_limit = task["max_extract_limit"]
        auto_prelabel = task["auto_prelabel"]
        scene_threshold = task.get("scene_threshold", 0.5)
        auto_caption = task.get("auto_caption", False)
        auto_vqa = task.get("auto_vqa", False)
        vqa_question = task.get("vqa_question", None)

        import_tasks_status[task_id]["status"] = "processing"
        import_tasks_status[task_id]["message"] = "正在打开视频并读取帧结构..."
        import_tasks_status[task_id]["progress"] = 5.0

        try:
            # 1. 检查 Celery 可用性与在线 worker
            use_distributed = False
            prelabel_role = _load_video_prelabel_role(self.config) if auto_prelabel else None
            slice_size = 10
            model_path = prelabel_role.model_path if prelabel_role else None
            conf_threshold = 0.0
            if prelabel_role:
                if prelabel_role.confidence_threshold is not None:
                    conf_threshold = prelabel_role.confidence_threshold
                else:
                    raw_threshold = self.config.get("models.local.onnx.conf_threshold")
                    if raw_threshold is None:
                        raise ValueError("Missing required configuration: models.local.onnx.conf_threshold")
                    conf_threshold = float(raw_threshold)

            if prelabel_role and self.config and self.db:
                slice_size = int(self.config.get("celery.slice_size", 10))
                broker_url = self.config.get("celery.broker_url", "redis://127.0.0.1:6379/0")
                if is_redis_available(broker_url):
                    workers = self.db.get_all_celery_workers()
                    import datetime
                    now = datetime.datetime.utcnow()
                    timeout = float(self.config.get("celery.heartbeat_timeout", 15.0))

                    online_workers = []
                    for w in workers:
                        updated_at = w.get("updated_at")
                        if not updated_at:
                            continue
                        elapsed = (now - updated_at).total_seconds()
                        status = w["status"]
                        if status.startswith("{"):
                            try:
                                import json
                                telemetry = json.loads(status)
                                status = telemetry.get("status", "online")
                            except Exception:
                                pass
                        if status == "online" and elapsed <= timeout:
                            online_workers.append(w)

                    if online_workers:
                        use_distributed = True
                        print(f"[Video Queue] Distributed pre-labeling activated with {len(online_workers)} workers.")

            model_adapter = None
            if prelabel_role and not use_distributed and self.config:
                if os.path.exists(model_path):
                    try:
                        model_adapter = ONNXModelAdapter(self.config, model_path, model_type=prelabel_role.task_type)
                        print(
                            "[Video Queue] Successfully loaded configured video pre-label model "
                            f"'{prelabel_role.role}' from {model_path}."
                        )
                    except Exception as err:
                        print(f"[Video Queue] Failed to load ONNX model for local pre-labeling: {err}")
                else:
                    print(f"[Video Queue] Configured video pre-label model not found: {model_path}")

            # 初始化 APIModelAdapter（如果开启多模态标注）
            api_adapter = None
            if (auto_caption or auto_vqa) and self.config:
                try:
                    api_adapter = APIModelAdapter(self.config)
                except Exception as e:
                    print(f"[Video Queue] Failed to initialize APIModelAdapter: {e}")

            # 初始化图像质量初筛器
            quality_filter = ImageQualityFilter(self.config)

            # 2. 开始抽帧流程
            cap = cv2.VideoCapture(video_path)
            if not cap.isOpened():
                raise IOError("Failed to open video file using OpenCV.")

            fps = cap.get(cv2.CAP_PROP_FPS)
            if fps <= 0:
                fps = 25.0

            total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
            width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
            height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))

            video_basename = os.path.splitext(os.path.basename(video_path))[0]
            frame_interval = max(1, int(fps / sample_rate))

            frame_idx = 0
            saved_count = 0
            prev_gray = None
            prev_hist = None
            pending_slice_frames = []

            import_tasks_status[task_id]["progress"] = 10.0
            import_tasks_status[task_id]["message"] = "开始提取视频帧并进行特征比对..."

            while True:
                ret, frame = cap.read()
                if not ret:
                    break

                if saved_count >= max_extract_limit:
                    break

                # 帧前置质量初筛：不合规帧直接丢弃，不作为候选
                if not quality_filter.check_quality(frame):
                    frame_idx += 1
                    continue

                should_save = False
                current_gray = None
                current_hist = None

                if method == "fps":
                    if frame_idx % frame_interval == 0:
                        should_save = True
                elif method == "motion":
                    small_frame = cv2.resize(frame, (320, 240)) if (width > 320 or height > 240) else frame
                    current_gray = cv2.cvtColor(small_frame, cv2.COLOR_BGR2GRAY)
                    current_gray = cv2.GaussianBlur(current_gray, (15, 15), 0)

                    if prev_gray is not None:
                        diff = cv2.absdiff(prev_gray, current_gray)
                        _, thresh = cv2.threshold(diff, 20, 255, cv2.THRESH_BINARY)
                        motion_ratio = (np.sum(thresh == 255) / thresh.size) * 100.0
                        if motion_ratio > motion_threshold:
                            should_save = True
                    else:
                        should_save = True
                elif method == "scene":
                    small_frame = cv2.resize(frame, (160, 120)) if (width > 160 or height > 120) else frame
                    hsv = cv2.cvtColor(small_frame, cv2.COLOR_BGR2HSV)
                    current_hist = cv2.calcHist([hsv], [0, 1], None, [30, 32], [0, 180, 0, 256])
                    cv2.normalize(current_hist, current_hist, 0, 1, cv2.NORM_MINMAX)

                    if prev_hist is not None:
                        score = cv2.compareHist(prev_hist, current_hist, cv2.HISTCMP_CORREL)
                        if score < scene_threshold:
                            should_save = True
                    else:
                        should_save = True

                if should_save:
                    filename = f"{video_basename}_frame_{frame_idx}_{uuid.uuid4().hex[:6]}.jpg"
                    save_path = os.path.join(raw_dir, filename)
                    cv2.imwrite(save_path, frame)

                    # 仅在物理写入成功后，才更新对比基准以去重
                    if method == "motion":
                        prev_gray = current_gray
                    elif method == "scene":
                        prev_hist = current_hist

                    if self.db:
                        image_id = self.db.add_image(filename=filename, local_path=save_path)

                        if use_distributed:
                            pending_slice_frames.append({"id": image_id, "path": save_path})
                            if len(pending_slice_frames) >= slice_size:
                                from src.runtime.celery_app import run_prelabel_slice
                                run_prelabel_slice.delay(pending_slice_frames.copy(), model_path, conf_threshold)
                                pending_slice_frames.clear()
                        else:
                            # 3. 运行本地检测模型预标注
                            if model_adapter is not None:
                                try:
                                    detections = model_adapter.predict_detection(frame)
                                    anns = []
                                    for det in detections:
                                        anns.append({
                                            "label": det["label"],
                                            "box": det["box"],
                                            "confidence": float(det["confidence"]),
                                            "is_ai_prelabeled": 1
                                        })
                                    if anns:
                                        self.db.save_annotations(image_id, "detection", anns)
                                except Exception as pred_err:
                                    print(f"[Video Queue] Pre-labeling prediction failed: {pred_err}")

                            # 4. 运行大模型详细描述预标注
                            if auto_caption and api_adapter is not None:
                                try:
                                    caption_text = api_adapter.predict_caption(save_path)
                                    if caption_text:
                                        self.db.save_annotations(image_id, "caption", [{
                                            "label": "caption",
                                            "confidence": 1.0,
                                            "is_ai_prelabeled": 1,
                                            "text_payload": caption_text
                                        }])
                                except Exception as cap_err:
                                    print(f"[Video Queue] Auto caption failed: {cap_err}")

                            # 5. 运行大模型 VQA 对生成预标注
                            if auto_vqa and api_adapter is not None:
                                try:
                                    q = vqa_question or "Describe what is happening in the image."
                                    answer_text = api_adapter.predict_vqa(save_path, question=q)
                                    if answer_text:
                                        self.db.save_annotations(image_id, "vqa", [{
                                            "label": q,
                                            "confidence": 1.0,
                                            "is_ai_prelabeled": 1,
                                            "text_payload": answer_text
                                        }])
                                except Exception as vqa_err:
                                    print(f"[Video Queue] Auto VQA failed: {vqa_err}")

                    saved_count += 1
                    import_tasks_status[task_id]["extracted_count"] = saved_count

                if total_frames > 0:
                    current_progress = 10.0 + (frame_idx / total_frames) * 85.0
                    import_tasks_status[task_id]["progress"] = round(min(98.0, current_progress), 1)

                frame_idx += 1

            cap.release()

            # 4. 分发最后未满一组 slice_size 的大尺度分布式任务
            if use_distributed and pending_slice_frames:
                from src.runtime.celery_app import run_prelabel_slice
                run_prelabel_slice.delay(pending_slice_frames.copy(), model_path, conf_threshold)
                pending_slice_frames.clear()

            import_tasks_status[task_id]["status"] = "completed"
            import_tasks_status[task_id]["progress"] = 100.0
            msg = f"成功提取 {saved_count} 帧图像"
            if prelabel_role or auto_caption or auto_vqa:
                msg += "并完成自动多模态预标注。"
            else:
                msg += "。"
            import_tasks_status[task_id]["message"] = msg

        except Exception as e:
            print(f"[Video Queue] Failed to process task {task_id}: {e}")
            import_tasks_status[task_id]["status"] = "failed"
            import_tasks_status[task_id]["message"] = f"切帧失败: {str(e)}"
