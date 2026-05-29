import os
import cv2
import queue
import threading
from typing import Optional
from src.config.config_manager import ConfigManager
from src.processor.pipeline import ImageProcessingPipeline

class VideoProcessor:
    """
    视频数据预处理执行引擎。
    负责将视频流切帧，送入图像处理 Pipeline 进行算子处理，最后重新合流并导出为新视频。
    支持多线程双缓冲加速机制（异步读帧与异步写帧并发执行），提升大规模复杂算子的导出吞吐性能。
    符合开闭原则（OCP）与单一职责原则（SRP）。
    """
    
    def __init__(self, config_manager: ConfigManager):
        self.config = config_manager

    def process_video(self, video_path: str, pipeline: ImageProcessingPipeline, output_path: str, on_progress = None, adaptive_fps_step: int = 1) -> None:
        """
        处理视频核心入口。
        自适应读取全局配置以选择多线程异步加速或单线程同步导出。
        """
        async_acc = self.config.get("processors.video_processing.async_acceleration", True)
        
        if async_acc:
            try:
                self._process_video_async(video_path, pipeline, output_path, on_progress=on_progress, adaptive_fps_step=adaptive_fps_step)
            except Exception as e:
                print(f"Warning: Async video processing failed ({e}). Falling back to sync mode...")
                self._process_video_sync(video_path, pipeline, output_path, on_progress=on_progress, adaptive_fps_step=adaptive_fps_step)
        else:
            self._process_video_sync(video_path, pipeline, output_path, on_progress=on_progress, adaptive_fps_step=adaptive_fps_step)

    def _process_video_sync(self, video_path: str, pipeline: ImageProcessingPipeline, output_path: str, on_progress = None, adaptive_fps_step: int = 1) -> None:
        """单线程同步退化模式"""
        if not os.path.exists(video_path):
            raise FileNotFoundError(f"Input video file not found: {video_path}")
            
        cap = cv2.VideoCapture(video_path)
        if not cap.isOpened():
            raise ValueError(f"Could not open video file: {video_path}")
            
        fps = cap.get(cv2.CAP_PROP_FPS)
        out_fps = fps / adaptive_fps_step if fps > 0 else 25.0 / adaptive_fps_step
        total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        current_frame = 0
        out = None
        
        try:
            while True:
                ret, frame = cap.read()
                if not ret:
                    break
                
                current_frame += 1
                if adaptive_fps_step > 1 and current_frame % adaptive_fps_step != 0:
                    # 自适应跳帧抽稀以降低 CPU/IO 负荷
                    continue
                
                processed_frame = pipeline.execute(frame)
                
                if on_progress:
                    on_progress(current_frame, total_frames)
                    
                if processed_frame is None:
                    continue
                
                if len(processed_frame.shape) == 2:
                    processed_frame = cv2.cvtColor(processed_frame, cv2.COLOR_GRAY2BGR)
                    
                if out is None:
                    h, w = processed_frame.shape[:2]
                    fourcc = cv2.VideoWriter_fourcc(*'avc1')
                    out = cv2.VideoWriter(output_path, fourcc, out_fps, (w, h))
                    
                out.write(processed_frame)
        finally:
            cap.release()
            if out is not None:
                out.release()

    def _process_video_async(self, video_path: str, pipeline: ImageProcessingPipeline, output_path: str, on_progress = None, adaptive_fps_step: int = 1) -> None:
        """
        基于 Python Queue 与多线程的双缓冲异步加速模式。
        解耦 [视频解码I/O] -> [图像Pipeline计算] -> [视频编码写盘I/O] 流程。
        """
        if not os.path.exists(video_path):
            raise FileNotFoundError(f"Input video file not found: {video_path}")
            
        cap = cv2.VideoCapture(video_path)
        if not cap.isOpened():
            raise ValueError(f"Could not open video file: {video_path}")
            
        fps = cap.get(cv2.CAP_PROP_FPS)
        if fps <= 0:
            fps = 25.0
            
        out_fps = fps / adaptive_fps_step
        total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        current_frame = 0
        
        # 从配置中读取队列深度，防内存溢出（OOM）
        queue_size = self.config.get("processors.video_processing.queue_size", 128)
        
        input_queue = queue.Queue(maxsize=queue_size)
        output_queue = queue.Queue(maxsize=queue_size)
        
        # 哨兵标记，代表处理结束
        sentinel = "EOF"
        
        # 1. 读帧线程
        def fetch_frames():
            try:
                local_frame = 0
                while True:
                    ret, frame = cap.read()
                    if not ret:
                        break
                    local_frame += 1
                    if adaptive_fps_step > 1 and local_frame % adaptive_fps_step != 0:
                        # 物理跳过，直接释放 cv2 读到的 numpy 内存以降低 I/O 缓冲区开销
                        continue
                    input_queue.put(frame)
            except Exception as ex:
                print(f"Error in video frame fetcher thread: {ex}")
            finally:
                input_queue.put(sentinel)
                cap.release()
                
        # 2. 写帧线程
        write_error = [None]
        def write_frames():
            out = None
            try:
                while True:
                    processed_frame = output_queue.get()
                    if processed_frame is sentinel:
                        break
                        
                    # 灰度图格式兼容
                    if len(processed_frame.shape) == 2:
                        processed_frame = cv2.cvtColor(processed_frame, cv2.COLOR_GRAY2BGR)
                        
                    # 动态以第一帧的预处理后尺寸为准初始化 VideoWriter
                    if out is None:
                        h, w = processed_frame.shape[:2]
                        fourcc = cv2.VideoWriter_fourcc(*'avc1')
                        out = cv2.VideoWriter(output_path, fourcc, out_fps, (w, h))
                        
                    out.write(processed_frame)
            except Exception as ex:
                write_error[0] = ex
                print(f"Error in video frame writer thread: {ex}")
            finally:
                if out is not None:
                    out.release()
                    
        # 启动多线程
        fetch_thread = threading.Thread(target=fetch_frames, daemon=True)
        write_thread = threading.Thread(target=write_frames, daemon=True)
        
        fetch_thread.start()
        write_thread.start()
        
        # 3. 主线程进行 Pipeline 管道算法计算（CPU密集计算核心瓶颈）
        try:
            while True:
                # 主线程若监测到写入线程已经崩溃退出，提早抛弃处理，避免无谓计算
                if write_error[0] is not None:
                    break
                    
                frame = input_queue.get()
                if frame is sentinel:
                    break
                
                current_frame += 1
                try:
                    processed_frame = pipeline.execute(frame)
                except Exception as ex:
                    print(f"Frame processing error inside video loop: {ex}")
                    processed_frame = frame
                    
                if on_progress:
                    # 考虑到跳帧稀释，乘以自适应步长以确保进度条计算正确，且不越界
                    display_frame = min(current_frame * adaptive_fps_step, total_frames)
                    on_progress(display_frame, total_frames)
                    
                if processed_frame is None:
                    # 物理帧丢弃清洗
                    continue
                    
                output_queue.put(processed_frame)
        finally:
            # 物理级解阻防卡死机制：清除可能被塞满的 input_queue 从而强制解开 fetch_thread 的 put 阻塞
            try:
                while not input_queue.empty():
                    input_queue.get_nowait()
            except Exception:
                pass
                
            # 发送哨兵告知 write_thread 退出，若输出队列已满则进行快速冲刷
            try:
                output_queue.put(sentinel, timeout=1.0)
            except Exception:
                try:
                    while not output_queue.empty():
                        output_queue.get_nowait()
                    output_queue.put_nowait(sentinel)
                except Exception:
                    pass
            
        fetch_thread.join()
        write_thread.join()
        
        # 如果写盘发生异常，向路由端抛出错误，提供透明排错信息
        if write_error[0] is not None:
            raise RuntimeError(f"Video export writing thread failed: {str(write_error[0])}")
