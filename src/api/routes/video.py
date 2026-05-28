import os
import json
import uuid
import cv2
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel
from typing import List, Dict, Any, Optional

from src.config.config_manager import ConfigManager
from src.db.db_manager import DBManager
from src.processor.pipeline import ImageProcessingPipeline
from src.inference.onnx_adapter import ONNXModelAdapter
from src.processor.video_dispatcher import VideoTaskDispatcher, read_video_status

router = APIRouter()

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

@router.post("/process-video")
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
    查询后台异步视频处理的执行进度与状态
    """
    return read_video_status(task_id)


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
    列出所有已爬取和上传的视频文件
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
            videos.append({
                "filename": filename,
                "local_path": file_path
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
    获取系统中所有的视频预处理任务历史及实时状态列表
    """
    db = get_db(request)
    try:
        tasks = db.get_all_video_tasks()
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
