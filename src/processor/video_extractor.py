import os
import uuid
import cv2
import numpy as np
from typing import List, Dict, Any

def extract_video_frames_task(
    video_path: str,
    sample_rate: float,
    method: str,
    motion_threshold: float,
    raw_dir: str,
    max_extract_limit: int,
    scene_threshold: float = 0.5
) -> List[Dict[str, Any]]:
    """
    运行在独立子进程中的 CPU 密集型视频抽帧与算子计算任务。
    由于运行在 ProcessPoolExecutor 中，通过返回序列化的字典列表，彻底避免主进程 GIL 锁阻塞。
    """
    if not os.path.exists(video_path):
        raise FileNotFoundError(f"Video file not found at {video_path}")

    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        raise IOError("Failed to open video file using OpenCV.")

    fps = cap.get(cv2.CAP_PROP_FPS)
    if fps <= 0:
        fps = 25.0

    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))

    video_basename = os.path.splitext(os.path.basename(video_path))[0]
    imported_images = []
    frame_interval = max(1, int(fps / sample_rate))

    frame_idx = 0
    saved_count = 0
    prev_gray = None
    prev_hist = None

    while True:
        ret, frame = cap.read()
        if not ret:
            break

        if saved_count >= max_extract_limit:
            break

        should_save = False

        if method == "fps":
            if frame_idx % frame_interval == 0:
                should_save = True
        elif method == "motion":
            small_frame = cv2.resize(frame, (320, 240)) if (width > 320 or height > 240) else frame
            gray = cv2.cvtColor(small_frame, cv2.COLOR_BGR2GRAY)
            gray = cv2.GaussianBlur(gray, (15, 15), 0)

            if prev_gray is not None:
                diff = cv2.absdiff(prev_gray, gray)
                _, thresh = cv2.threshold(diff, 20, 255, cv2.THRESH_BINARY)
                motion_ratio = (np.sum(thresh == 255) / thresh.size) * 100.0
                if motion_ratio > motion_threshold:
                    should_save = True
            prev_gray = gray
        elif method == "scene":
            small_frame = cv2.resize(frame, (160, 120)) if (width > 160 or height > 120) else frame
            hsv = cv2.cvtColor(small_frame, cv2.COLOR_BGR2HSV)
            hist = cv2.calcHist([hsv], [0, 1], None, [30, 32], [0, 180, 0, 256])
            cv2.normalize(hist, hist, 0, 1, cv2.NORM_MINMAX)

            if prev_hist is not None:
                score = cv2.compareHist(prev_hist, hist, cv2.HISTCMP_CORREL)
                if score < scene_threshold:
                    should_save = True
            prev_hist = hist

        if should_save:
            filename = f"{video_basename}_frame_{frame_idx}_{uuid.uuid4().hex[:6]}.jpg"
            save_path = os.path.join(raw_dir, filename)
            cv2.imwrite(save_path, frame)

            imported_images.append({
                "filename": filename,
                "local_path": save_path
            })
            saved_count += 1

        frame_idx += 1

    cap.release()
    return imported_images
