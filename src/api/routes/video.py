import os
import json
import uuid
import cv2
import subprocess
from fastapi import APIRouter, HTTPException, Request, Depends
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel
from typing import List, Dict, Any, Optional

from src.config.config_manager import ConfigManager
from src.db.db_manager import DBManager
from src.processor.pipeline import ImageProcessingPipeline
from src.inference.onnx_adapter import ONNXModelAdapter
from src.processor.video_dispatcher import VideoTaskDispatcher, read_video_status
from src.api.rate_limiter import heavy_rate_limiter, common_rate_limiter

router = APIRouter()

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

# --- 辅助方法 ---
def get_db(request: Request) -> DBManager:
    return request.app.state.db

def get_config(request: Request) -> ConfigManager:
    return request.app.state.config

# --- 接口实现 ---

@router.post("/process-video", dependencies=[Depends(heavy_rate_limiter)])
async def process_video(req: ProcessVideoRequest, request: Request):
    """
    视频预处理接口 (异步分发模式，逐帧应用 Pipeline 算子并导出新视频)
    """
    config = get_config(request)
    
    if not os.path.exists(req.video_path):
        raise HTTPException(status_code=404, detail="Input video file not found")
        
    try:
        # 生成唯一任务ID，用于进度查询和会话隔离
        task_id = str(uuid.uuid4())
        
        # 使用分发器派发任务
        dispatcher = VideoTaskDispatcher(config)
        mode = dispatcher.dispatch(req.video_path, req.pipeline_configs, task_id)
        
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
    
    ext = os.path.splitext(file.filename)[1].lower()
    allowed_exts = {'.mp4', '.webm', '.avi', '.mov', '.mkv', '.ogg'}
    if ext not in allowed_exts:
        raise HTTPException(status_code=400, detail="Unsupported video format.")
        
    save_path = os.path.join(raw_dir, file.filename)
    try:
        with open(save_path, "wb") as buffer:
            shutil.copyfileobj(file.file, buffer)
        # 上传视频成功后自动启动 FFmpeg 后台转码 HLS
        generate_hls_stream(save_path)
        return {"status": "success", "video_path": save_path, "filename": file.filename}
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
    
    if not os.path.exists(video_path):
        raise HTTPException(status_code=404, detail="Video file not found")
        
    # 解析 pipeline_configs (从 JSON 字符串中反序列化)
    try:
        configs = json.loads(pipeline_configs)
    except Exception:
        configs = []
        
    # 实例化 pipeline
    pipeline = ImageProcessingPipeline.from_config_list(config, configs, db=db)
    
    # 如果有指定的模型权重，则加载检测模型
    model_adapter = None
    if model_path and os.path.exists(model_path):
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


@router.delete("/video-tasks/{task_id}")
async def delete_video_task(task_id: str, request: Request):
    """
    物理删除视频预处理任务日志记录以及已转码导出的 MP4 物理文件，杜绝磁盘残留
    """
    db = get_db(request)
    try:
        task = db.get_video_task_by_id(task_id)
        if not task:
            raise HTTPException(status_code=404, detail="Video task not found.")
            
        processed_path = task.get("processed_video_path")
        
        # 1. 物理删除磁盘导出的视频文件
        if processed_path and os.path.exists(processed_path):
            try:
                os.remove(processed_path)
            except Exception as file_err:
                print(f"Warning: Failed to delete processed video file {processed_path}: {file_err}")
                
        # 2. 物理删除本地的临时 json 进度缓冲文件
        runs_dir = db.config.get("storage.runs_dir", "data/runs")
        status_file = os.path.join(runs_dir, f"video_status_{task_id}.json")
        if os.path.exists(status_file):
            try:
                os.remove(status_file)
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


class FrameImportRequest(BaseModel):
    video_path: str
    sample_rate: float = 1.0       # 每秒抽样几帧
    method: str = "fps"            # fps or motion
    motion_threshold: float = 5.0  # 动能突变百分比阈值

@router.post("/import-frames")
async def import_frames(req: FrameImportRequest, request: Request):
    """
    流式抽帧导入数据大盘：从已有的视频中抽取图像帧并注册为标注数据集图片
    """
    db = get_db(request)
    config = get_config(request)
    
    if not os.path.exists(req.video_path):
        raise HTTPException(status_code=404, detail="Video file not found on disk.")
        
    cap = cv2.VideoCapture(req.video_path)
    if not cap.isOpened():
        raise HTTPException(status_code=500, detail="Failed to open video file using OpenCV.")
        
    fps = cap.get(cv2.CAP_PROP_FPS)
    if fps <= 0:
        fps = 25.0
        
    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    
    raw_dir = config.get("storage.raw_data_dir", "data/raw")
    os.makedirs(raw_dir, exist_ok=True)
    
    video_basename = os.path.splitext(os.path.basename(req.video_path))[0]
    
    imported_images = []
    frame_interval = max(1, int(fps / req.sample_rate))
    
    frame_idx = 0
    saved_count = 0
    
    import numpy as np
    prev_gray = None
    
    # 限制单次抽帧上限，防止磁盘溢出
    max_extract_limit = 200
    
    while True:
        ret, frame = cap.read()
        if not ret:
            break
            
        if saved_count >= max_extract_limit:
            break
            
        should_save = False
        
        if req.method == "fps":
            if frame_idx % frame_interval == 0:
                should_save = True
        elif req.method == "motion":
            small_frame = cv2.resize(frame, (320, 240)) if (width > 320 or height > 240) else frame
            gray = cv2.cvtColor(small_frame, cv2.COLOR_BGR2GRAY)
            gray = cv2.GaussianBlur(gray, (15, 15), 0)
            
            if prev_gray is not None:
                diff = cv2.absdiff(prev_gray, gray)
                _, thresh = cv2.threshold(diff, 20, 255, cv2.THRESH_BINARY)
                motion_ratio = (np.sum(thresh == 255) / thresh.size) * 100.0
                if motion_ratio > req.motion_threshold:
                    should_save = True
            prev_gray = gray
            
        if should_save:
            filename = f"{video_basename}_frame_{frame_idx}_{uuid.uuid4().hex[:6]}.jpg"
            save_path = os.path.join(raw_dir, filename)
            cv2.imwrite(save_path, frame)
            
            # 注册入数据库中
            image_id = db.add_image(filename=filename, local_path=save_path)
            
            imported_images.append({
                "id": image_id,
                "filename": filename,
                "local_path": save_path
            })
            saved_count += 1
            
        frame_idx += 1
        
    cap.release()
    return {
        "status": "success",
        "imported_count": saved_count,
        "images": imported_images,
        "message": f"Successfully extracted and imported {saved_count} frames into image dashboard."
    }
