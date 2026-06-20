import os
import json
import uuid
import cv2
import subprocess
from fastapi import APIRouter, HTTPException, Request, Depends
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel
from typing import List, Dict, Any, Optional

from src.api.dependencies import get_config, get_db
from src.processor.pipeline import ImageProcessingPipeline
from src.inference.onnx_adapter import ONNXModelAdapter
from src.processor.video_dispatcher import VideoTaskDispatcher, read_video_status
from src.api.rate_limiter import heavy_rate_limiter, common_rate_limiter
from src.security.path_policy import resolve_path_inside, safe_filename
from src.security.auth import require_admin_access

router = APIRouter()


def resolve_video_path(config, video_path: str) -> str:
    roots = [
        config.get("storage.raw_data_dir"),
        config.get("storage.processed_data_dir"),
    ]
    try:
        return str(
            resolve_path_inside(
                video_path,
                roots,
                must_exist=True,
                allowed_extensions=config.get("storage.upload.allowed_video_extensions"),
            )
        )
    except ValueError as exc:
        status_code = 404 if "existing file" in str(exc) else 403
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc


def resolve_model_path(config, model_path: str) -> str:
    try:
        return str(
            resolve_path_inside(
                model_path,
                [config.get("storage.model_dir")],
                must_exist=True,
                allowed_extensions=config.get("storage.upload.allowed_model_extensions"),
            )
        )
    except ValueError as exc:
        status_code = 404 if "existing file" in str(exc) else 403
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc


def generate_hls_stream(video_path: str) -> Optional[str]:
    """
    后台通过 FFmpeg 异步对原始视频文件进行 HLS 分片切片转码，
    并把输出 index.m3u8 和 .ts 放入与视频同级的 hls_{filename}/ 目录下。
    """
    if not video_path or not os.path.exists(video_path):
        return None

    dir_name = os.path.dirname(video_path)
    base_name = os.path.splitext(os.path.basename(video_path))[0]
    hls_dir = os.path.join(dir_name, f"hls_{base_name}")
    os.makedirs(hls_dir, exist_ok=True)

    output_m3u8 = os.path.join(hls_dir, "index.m3u8")
    # 如果已经转码过了，直接返回
    if os.path.exists(output_m3u8):
        return output_m3u8

    # FFmpeg 流式 HLS 转码切片指令，将长视频切片为 10s 的 ts 分片
    cmd = [
        "ffmpeg", "-y", "-i", video_path,
        "-profile:v", "baseline", "-level", "3.0",
        "-start_number", "0", "-hls_time", "10",
        "-hls_list_size", "0", "-f", "hls", output_m3u8
    ]

    try:
        creation_flags = 0
        if os.name == 'nt':
            # Windows 下不弹出终端窗口
            creation_flags = subprocess.CREATE_NO_WINDOW

        # 异步启动后台 FFmpeg 进程，完全不阻塞当前 HTTP 服务主线程
        subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=creation_flags)
        return output_m3u8
    except Exception as e:
        print(f"Warning: FFmpeg HLS conversion failed: {e}")
        return None

# --- 请求数据模型（Pydantic 验证） ---
class ProcessVideoRequest(BaseModel):
    video_path: str
    pipeline_configs: List[Dict[str, Any]]

# --- 接口实现 ---

@router.post("/process-video", dependencies=[Depends(heavy_rate_limiter)])
async def process_video(req: ProcessVideoRequest, request: Request):
    """
    视频预处理接口 (异步分发模式，逐帧应用 Pipeline 算子并导出新视频)
    """
    config = get_config(request)
    video_path = resolve_video_path(config, req.video_path)

    try:
        # 生成唯一任务ID，用于进度查询和会话隔离
        task_id = str(uuid.uuid4())

        # 使用分发器派发任务
        dispatcher = VideoTaskDispatcher(config)
        mode = dispatcher.dispatch(video_path, req.pipeline_configs, task_id)

        return {
            "status": "success",
            "message": f"Video processing task scheduled in backend (mode: {mode}).",
            "task_id": task_id
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Video processing scheduling failed: {str(e)}")


@router.get("/process-video/status")
async def get_video_status(task_id: str):
    """
    查询后台异步视频处理的执行进度与状态，自适应提供 HLS 切片地址
    """
    status = read_video_status(task_id)
    if status and status.get("status") == "completed":
        p_path = status.get("processed_video_path")
        if p_path and os.path.exists(p_path):
            hls_dir = os.path.join(os.path.dirname(p_path), f"hls_{os.path.splitext(os.path.basename(p_path))[0]}")
            hls_m3u8 = os.path.join(hls_dir, "index.m3u8")
            if not os.path.exists(hls_m3u8):
                generate_hls_stream(p_path)
            status["hls_path"] = f"/api/video/hls?path={hls_m3u8}" if os.path.exists(hls_m3u8) else None
        else:
            status["hls_path"] = None
    return status


@router.get("/processed-video")
async def get_processed_video(path: str, request: Request):
    """
    获取处理后视频的文件流以供前端播放
    """
    config = get_config(request)
    processed_dir = config.get("storage.processed_data_dir", "data/processed")

    # 安全验证：防止路径穿越任意文件下载
    abs_path = os.path.abspath(path)
    abs_processed_dir = os.path.abspath(processed_dir)

    prefix = abs_processed_dir if abs_processed_dir.endswith(os.sep) else abs_processed_dir + os.sep
    if not abs_path.startswith(prefix) and abs_path != abs_processed_dir:
        raise HTTPException(status_code=403, detail="Access denied. Path is outside processed directory.")

    if not os.path.exists(abs_path):
        raise HTTPException(status_code=404, detail="Processed video file not found")

    return FileResponse(abs_path, media_type="video/mp4")


@router.get("/video-stream")
async def get_video_stream(path: str, request: Request):
    """
    Stream a raw or processed video file for browser preview.
    """
    config = get_config(request)
    video_path = resolve_video_path(config, path)
    return FileResponse(video_path, media_type="video/mp4")


@router.get("/video/hls")
async def get_video_hls(path: str, request: Request):
    """
    流式 HLS 媒体分发接口，自动根据后缀分发 index.m3u8 索引和 *.ts 切片分片
    """
    config = get_config(request)

    # 路径安全沙箱校验，防御路径穿越任意文件读取攻击
    raw_dir = config.get("storage.raw_data_dir", "data/raw")
    processed_dir = config.get("storage.processed_data_dir", "data/processed")

    abs_path = os.path.abspath(path)
    abs_raw = os.path.abspath(raw_dir)
    abs_proc = os.path.abspath(processed_dir)

    is_safe = False
    for allowed_dir in (abs_raw, abs_proc):
        prefix = allowed_dir if allowed_dir.endswith(os.sep) else allowed_dir + os.sep
        if abs_path.startswith(prefix) or abs_path == allowed_dir:
            is_safe = True
            break

    if not is_safe:
        raise HTTPException(status_code=403, detail="Access denied. Path is outside allowed media directories.")

    if not os.path.exists(abs_path):
        raise HTTPException(status_code=404, detail="HLS media component not found on disk.")

    if abs_path.endswith(".m3u8"):
        return FileResponse(abs_path, media_type="application/x-mpegURL")
    elif abs_path.endswith(".ts"):
        return FileResponse(abs_path, media_type="video/MP2T")
    else:
        raise HTTPException(status_code=400, detail="Invalid HLS media component format.")


@router.post("/upload-video")
async def upload_video(request: Request):
    """
    本地视频上传接口
    """
    from fastapi import UploadFile
    import shutil

    form = await request.form()
    file = form.get("file")
    if not file or not isinstance(file, UploadFile):
        raise HTTPException(status_code=400, detail="No video file provided.")

    config = get_config(request)
    raw_dir = config.get("storage.raw_data_dir", "data/raw")
    os.makedirs(raw_dir, exist_ok=True)

    try:
        filename = safe_filename(file.filename)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    ext = os.path.splitext(filename)[1].lower()
    allowed_exts = set(config.get("storage.upload.allowed_video_extensions"))
    if ext not in allowed_exts:
        raise HTTPException(status_code=400, detail="Unsupported video format.")

    save_path = str(resolve_path_inside(os.path.join(raw_dir, filename), [raw_dir]))
    max_bytes = int(config.get("storage.upload.max_video_size_bytes"))
    try:
        with open(save_path, "wb") as buffer:
            total = 0
            while True:
                chunk = file.file.read(int(config.get("storage.upload.stream_chunk_size_bytes")))
                if not chunk:
                    break
                total += len(chunk)
                if total > max_bytes:
                    raise HTTPException(status_code=413, detail="Video exceeds configured upload size limit.")
                buffer.write(chunk)
        # 上传视频成功后自动启动 FFmpeg 后台转码 HLS
        generate_hls_stream(save_path)
        return {"status": "success", "video_path": save_path, "filename": filename}
    except HTTPException:
        if os.path.exists(save_path):
            os.remove(save_path)
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Upload failed: {str(e)}")


@router.get("/raw-video")
async def get_raw_video(path: str, request: Request):
    """
    获取原始视频的文件流以供前端播放
    """
    config = get_config(request)
    raw_dir = config.get("storage.raw_data_dir", "data/raw")

    # 安全验证：防止路径穿越任意文件下载
    abs_path = os.path.abspath(path)
    abs_raw_dir = os.path.abspath(raw_dir)

    prefix = abs_raw_dir if abs_raw_dir.endswith(os.sep) else abs_raw_dir + os.sep
    if not abs_path.startswith(prefix) and abs_path != abs_raw_dir:
        raise HTTPException(status_code=403, detail="Access denied. Path is outside raw directory.")

    if not os.path.exists(abs_path):
        raise HTTPException(status_code=404, detail="Raw video file not found")

    return FileResponse(abs_path, media_type="video/mp4")


@router.get("/videos")
async def list_videos(request: Request):
    """
    列出所有已爬取和上传的视频文件，带 HLS 自动检测与静默转码
    """
    config = get_config(request)
    raw_dir = config.get("storage.raw_data_dir", "data/raw")
    os.makedirs(raw_dir, exist_ok=True)

    allowed_exts = {'.mp4', '.webm', '.avi', '.mov', '.mkv', '.ogg'}
    videos = []

    for filename in os.listdir(raw_dir):
        ext = os.path.splitext(filename)[1].lower()
        if ext in allowed_exts:
            file_path = os.path.join(raw_dir, filename)

            # 检测是否已存在转码的 HLS 切片
            base_name = os.path.splitext(filename)[0]
            hls_m3u8 = os.path.join(raw_dir, f"hls_{base_name}", "index.m3u8")

            # 活性静默转码：如果还未生成 m3u8，则在后台默默触发 FFmpeg 转换
            if not os.path.exists(hls_m3u8):
                generate_hls_stream(file_path)

            videos.append({
                "filename": filename,
                "local_path": file_path,
                "hls_path": f"/api/video/hls?path={hls_m3u8}" if os.path.exists(hls_m3u8) else None
            })

    return videos


@router.get("/video-feed")
async def video_feed(
    video_path: str,
    pipeline_configs: str = "[]",
    model_path: str = None,
    request: Request = None
):
    """
    实时视频融合预览流 (MJPEG 格式)
    """
    config = get_config(request)
    db = get_db(request)
    video_path = resolve_video_path(config, video_path)

    # 解析 pipeline_configs (从 JSON 字符串中反序列化)
    try:
        configs = json.loads(pipeline_configs)
    except Exception:
        configs = []

    # 实例化 pipeline (自适应支持 DAG 与普通链式)
    is_dag = False
    if configs and isinstance(configs, list):
        is_dag = any(isinstance(item, dict) and "id" in item for item in configs)

    if is_dag:
        from src.processor.pipeline import DAGImageProcessingPipeline
        pipeline = DAGImageProcessingPipeline.from_dag_config(config, configs, db=db)
    else:
        pipeline = ImageProcessingPipeline.from_config_list(config, configs, db=db)

    # 如果有指定的模型权重，则加载检测模型
    model_adapter = None
    if model_path:
        model_path = resolve_model_path(config, model_path)
        try:
            model_adapter = ONNXModelAdapter(config, model_path, model_type="detection")
        except Exception as e:
            print(f"Error loading ONNX model in video feed: {e}")

    def frame_generator():
        cap = cv2.VideoCapture(video_path)
        if not cap.isOpened():
            return

        while True:
            ret, frame = cap.read()
            if not ret:
                # 循环播放视频，给用户带来无缝预览大屏的极佳视觉体验
                cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                continue

            # 1. 应用预处理管道
            try:
                processed_frame = pipeline.execute(frame)
            except Exception:
                processed_frame = frame

            if processed_frame is None:
                # 物理清洗过滤帧：如果本帧被过滤丢弃，则不渲染发送
                continue

            # 2. 自适应处理单通道灰度图（以供画框渲染）
            if len(processed_frame.shape) == 2:
                processed_frame = cv2.cvtColor(processed_frame, cv2.COLOR_GRAY2BGR)

            # 3. 实时 YOLO 检测并融合画框
            if model_adapter is not None:
                try:
                    detections = model_adapter.predict_detection(processed_frame)
                    h_p, w_p = processed_frame.shape[:2]

                    for det in detections:
                        ymin, xmin, ymax, xmax = det["box"]
                        # 还原归一化坐标为绝对像素坐标
                        x1 = int(xmin * w_p)
                        y1 = int(ymin * h_p)
                        x2 = int(xmax * w_p)
                        y2 = int(ymax * h_p)

                        label = det["label"]
                        conf = det["confidence"]

                        # 绘制亮紫色高清晰度框
                        cv2.rectangle(processed_frame, (x1, y1), (x2, y2), (168, 85, 247), 2)

                        # 绘制毛玻璃质感文本框背景
                        text = f"{label} {conf:.2f}"
                        (text_w, text_h), baseline = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, 0.45, 1)
                        cv2.rectangle(processed_frame, (x1, y1 - text_h - 6), (x1 + text_w + 4, y1), (168, 85, 247), -1)
                except Exception as e:
                    print(f"Error drawing detections in live video feed: {e}")

            # 4. 压缩为 JPEG 字节
            _, jpeg = cv2.imencode('.jpg', processed_frame)
            frame_bytes = jpeg.tobytes()

            yield (b'--frame\n'
                   b'Content-Type: image/jpeg\n\n' + frame_bytes + b'\n')

        cap.release()

    return StreamingResponse(frame_generator(), media_type="multipart/x-mixed-replace; boundary=frame")


@router.get("/video-tasks")
async def list_video_tasks(request: Request):
    """
    获取系统中所有的视频预处理任务历史及实时状态列表，带 HLS 自适应检测
    """
    db = get_db(request)
    try:
        tasks = db.get_all_video_tasks()
        for task in tasks:
            if task.get("status") == "completed":
                p_path = task.get("processed_video_path")
                if p_path and os.path.exists(p_path):
                    # 确定 HLS 物理路径
                    hls_dir = os.path.join(os.path.dirname(p_path), f"hls_{os.path.splitext(os.path.basename(p_path))[0]}")
                    hls_m3u8 = os.path.join(hls_dir, "index.m3u8")

                    if not os.path.exists(hls_m3u8):
                        generate_hls_stream(p_path)

                    task["hls_path"] = f"/api/video/hls?path={hls_m3u8}" if os.path.exists(hls_m3u8) else None
                else:
                    task["hls_path"] = None
            else:
                task["hls_path"] = None
        return tasks
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to query video tasks: {str(e)}")


@router.delete("/video-tasks/{task_id}", dependencies=[Depends(require_admin_access)])
async def delete_video_task(task_id: str, request: Request):
    """
    物理删除视频预处理任务日志记录以及已转码导出的 MP4 物理文件，杜绝磁盘残留
    """
    db = get_db(request)
    try:
        from src.storage.quarantine import QuarantineManager

        task = db.get_video_task_by_id(task_id)
        if not task:
            raise HTTPException(status_code=404, detail="Video task not found.")

        processed_path = task.get("processed_video_path")
        quarantine = QuarantineManager(db.config)

        # 1. 隔离磁盘导出的视频文件，保留审计与恢复窗口
        if processed_path and os.path.exists(processed_path):
            try:
                quarantine.quarantine(
                    processed_path,
                    reason=f"manual_video_task_delete:{task_id}",
                )
            except Exception as file_err:
                print(f"Warning: Failed to quarantine processed video file {processed_path}: {file_err}")

        # 2. 隔离本地的临时 json 进度缓冲文件
        runs_dir = db.config.get("storage.runs_dir", "data/runs")
        status_file = os.path.join(runs_dir, f"video_status_{task_id}.json")
        if os.path.exists(status_file):
            try:
                quarantine.quarantine(
                    status_file,
                    reason=f"manual_video_status_delete:{task_id}",
                )
            except Exception:
                pass

        # 3. 从 Redis 缓存中清除该进度状态
        from src.config.redis_client import get_redis_client
        r = get_redis_client()
        if r is not None:
            try:
                r.delete(f"shujucaiji:video_status:{task_id}")
            except Exception:
                pass

        # 4. 从 SQLite 数据库中物理清除该任务条目
        success = db.delete_video_task(task_id)
        if not success:
            raise HTTPException(status_code=500, detail="Failed to delete video task record from database.")

        return {"status": "success", "message": f"Video task {task_id} and its files deleted successfully."}
    except Exception as e:
        if isinstance(e, HTTPException):
            raise e
        raise HTTPException(status_code=500, detail=f"Failed to delete video task: {str(e)}")


import concurrent.futures
import asyncio
from typing import Optional

_process_pool: Optional[concurrent.futures.ProcessPoolExecutor] = None

def get_process_pool(max_workers: int) -> concurrent.futures.ProcessPoolExecutor:
    global _process_pool
    if _process_pool is None:
        _process_pool = concurrent.futures.ProcessPoolExecutor(max_workers=max_workers)
    return _process_pool

class FrameImportRequest(BaseModel):
    video_path: str
    sample_rate: float = 1.0       # 每秒抽样几帧
    method: str = "fps"            # fps, motion, or scene
    motion_threshold: float = 5.0  # 动能突变百分比阈值
    auto_prelabel: bool = True     # 是否启用配置的检测模型自动预标注
    scene_threshold: float = 0.5   # 场景直方图判定阈值
    auto_caption: bool = False     # 是否自动生成多模态详细描述 (Caption)
    auto_vqa: bool = False         # 是否自动生成视觉问答对
    vqa_question: Optional[str] = None # VQA提问词，若为 None 则自动生成通用问答

@router.post("/import-frames")
async def import_frames(req: FrameImportRequest, request: Request):
    """
    流式抽帧导入数据大盘：从已有的视频中抽取图像帧并注册为标注数据集图片。
    改写为非阻塞异步排队机制，由守护进程池及 ONNX 预标注引擎完成。
    """
    db = get_db(request)
    config = get_config(request)

    video_path = resolve_video_path(config, req.video_path)

    raw_dir = config.get("storage.raw_data_dir", "data/raw")
    os.makedirs(raw_dir, exist_ok=True)

    max_extract_limit = 200

    from src.processor.video_queue import VideoImportQueueManager
    manager = VideoImportQueueManager(config, db)

    task_id = manager.enqueue_task(
        video_path=video_path,
        sample_rate=req.sample_rate,
        method=req.method,
        motion_threshold=req.motion_threshold,
        raw_dir=raw_dir,
        max_extract_limit=max_extract_limit,
        auto_prelabel=req.auto_prelabel,
        scene_threshold=req.scene_threshold,
        auto_caption=req.auto_caption,
        auto_vqa=req.auto_vqa,
        vqa_question=req.vqa_question
    )

    return {
        "status": "success",
        "task_id": task_id,
        "message": "视频切帧与自动预标注任务已成功推入后台排队序列。"
    }

@router.get("/import-frames/status")
async def get_import_frames_status(task_id: str):
    """
    获取后台视频切帧与预标注任务的实时状态与百分比进度
    """
    from src.processor.video_queue import import_tasks_status
    if task_id not in import_tasks_status:
        raise HTTPException(status_code=404, detail="Import task not found")
    return import_tasks_status[task_id]

@router.get("/import-frames/sse")
async def import_frames_sse(task_id: str):
    """
    通过 Server-Sent Events (SSE) 向前端实时推送视频切帧进度
    """
    from src.processor.video_queue import import_tasks_status
    import asyncio

    async def event_generator():
        while True:
            if task_id not in import_tasks_status:
                yield f"data: {json.dumps({'status': 'failed', 'message': 'Task not found'})}\n\n"
                break

            status = import_tasks_status[task_id]
            yield f"data: {json.dumps(status, ensure_ascii=False)}\n\n"

            if status.get("status") in ("completed", "failed"):
                break

            await asyncio.sleep(0.5)

    return StreamingResponse(event_generator(), media_type="text/event-stream")

class PropagateAnnotationsRequest(BaseModel):
    source_image_id: int
    target_image_ids: List[int]
    annotation_type: Optional[str] = "detection"

@router.post("/video/propagate-annotations", dependencies=[Depends(common_rate_limiter)])
async def propagate_annotations_endpoint(req: PropagateAnnotationsRequest, request: Request):
    """
    跨帧标注追踪传播接口。
    沿时序链（例如 frame1 -> frame2 -> frame3）级联追踪目标检测框，并自动保存到对应目标帧。
    若 OpenCV Tracker 缺失，将自动降级为拷贝平移。
    """
    config = get_config(request)
    db = get_db(request)

    src_img_info = db.get_image_by_id(req.source_image_id)
    if not src_img_info:
        raise HTTPException(status_code=404, detail="Source image frame not found.")

    # 查找源帧上已有的标注
    src_anns = db.get_annotations_for_image(req.source_image_id)
    target_type = req.annotation_type or "detection"
    valid_src_anns = [
        ann for ann in src_anns 
        if ann.get("annotation_type") == target_type
    ]
    if not valid_src_anns:
        return {
            "status": "success",
            "message": "No annotations found to propagate on the source frame.",
            "propagated_count": 0
        }

    from src.processor.tracking_service import VideoFrameTrackerService
    tracker_service = VideoFrameTrackerService(config)

    propagated_count = 0
    current_img_path = src_img_info["local_path"]
    current_anns = valid_src_anns

    for dst_id in req.target_image_ids:
        dst_img_info = db.get_image_by_id(dst_id)
        if not dst_img_info:
            continue
        dst_img_path = dst_img_info["local_path"]

        # 执行追踪传播
        tracked_anns = tracker_service.propagate_annotations(current_img_path, dst_img_path, current_anns)
        
        if tracked_anns:
            save_list = []
            for ann in tracked_anns:
                item = {
                    "label": ann.get("label"),
                    "box": ann.get("box"),
                    "polygon": ann.get("polygon"),
                    "confidence": ann.get("confidence", 1.0),
                    "is_ai": True
                }
                save_list.append(item)
            
            db.save_annotations(dst_id, target_type, save_list)
            propagated_count += 1

            # 沿时序链继续往下传播
            current_img_path = dst_img_path
            current_anns = tracked_anns

    return {
        "status": "success",
        "message": f"Successfully propagated annotations to {propagated_count} frames.",
        "propagated_count": propagated_count
    }

