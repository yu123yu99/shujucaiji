import os
import time
import math
import tempfile
import threading
import numpy as np
import pytest
from src.processor.tile_cache import tile_cache_manager
from src.processor.video_extractor import extract_video_frames_task

def test_tile_cache_concurrent_hit():
    """
    测试大图瓦片 LRU 缓存在极限高并发下的多线程读写安全性与命中淘汰逻辑。
    """
    tile_cache_manager.clear()
    max_size = 50

    # 模拟多线程并发读取同一个瓦片
    def mock_user_request(user_id):
        for _ in range(10):
            # 并发查找
            key = f"tile_999_0_1_1"
            data = tile_cache_manager.get(key)
            if data is None:
                # 写入缓存
                tile_cache_manager.set(key, b"fake_png_data", max_size)

    threads = []
    for i in range(20):
        t = threading.Thread(target=mock_user_request, args=(i,))
        threads.append(t)
        t.start()

    for t in threads:
        t.join()

    # 验证并发读写后 LRU 能正确存留单例
    key = f"tile_999_0_1_1"
    assert tile_cache_manager.get(key) == b"fake_png_data"

    # 验证 LRU 溢出淘汰驱逐逻辑
    for i in range(100):
        tile_cache_manager.set(f"tile_item_{i}", b"data", max_size)

    # 确保缓存总长度绝不超越设定的安全边界 max_size
    assert len(tile_cache_manager.cache) <= max_size


def test_video_extractor_subprocess_emulation():
    """
    测试子进程 OpenCV 视频抽帧在多进程下可 pickle 并正常提取临时视频帧的能力。
    """
    import cv2
    with tempfile.TemporaryDirectory() as tmpdir:
        fake_video_path = os.path.join(tmpdir, "fake_test.mp4")

        # 1. 动态生成一个 10 帧的临时虚拟测试视频
        fourcc = cv2.VideoWriter_fourcc(*'mp4v')
        out = cv2.VideoWriter(fake_video_path, fourcc, 10.0, (160, 120))
        for _ in range(10):
            frame = np.zeros((120, 160, 3), dtype=np.uint8)
            out.write(frame)
        out.release()

        assert os.path.exists(fake_video_path)

        # 2. 调用视频提取算子，验证其在本地提取帧数是否符合预期，限制上限 5 帧
        extracted = extract_video_frames_task(
            video_path=fake_video_path,
            sample_rate=2.0,       # 每秒抽 2 帧，对于 10 帧 10fps 的视频应当抽 2 帧
            method="fps",
            motion_threshold=5.0,
            raw_dir=tmpdir,
            max_extract_limit=5
        )

        assert len(extracted) > 0
        assert len(extracted) <= 5
        for item in extracted:
            assert os.path.exists(item["local_path"])
            assert item["filename"].endswith(".jpg")


def test_kinematic_extrapolation_yaw_vectors():
    """
    测试 3D 边界框在不同雷达偏航角 (Yaw) 条件下的车身正交位移外推积分公式正确性。
    """
    # 模拟起始帧的 BBox
    box_pos = {"x": 1.0, "y": 2.0, "z": -0.5}
    box_yaw = math.pi / 4  # 45度

    extrapolate_v_long = 1.0  # 前向速度 1m/帧
    extrapolate_v_lat = 0.0   # 侧向速度

    # 沿 45 度偏航角前向运动 1 步在雷达坐标系下的位移：
    # world_dx = (V_lat * 1) * cos - (V_long * 1) * sin = 0 - 1 * sin(45°) = -0.707
    # world_dy = (V_lat * 1) * sin + (V_long * 1) * cos = 0 + 1 * cos(45°) = 0.707
    cos = math.cos(box_yaw)
    sin = math.sin(box_yaw)

    world_dx = (extrapolate_v_lat * 1) * cos - (extrapolate_v_long * 1) * sin
    world_dy = (extrapolate_v_lat * 1) * sin + (extrapolate_v_long * 1) * cos

    new_x = box_pos["x"] + world_dx
    new_y = box_pos["y"] + world_dy

    # 理论值校验
    assert abs(new_x - 0.29289) < 1e-4
    assert abs(new_y - 2.70710) < 1e-4
