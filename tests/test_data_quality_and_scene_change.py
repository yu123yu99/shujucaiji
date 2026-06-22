import unittest
from unittest.mock import MagicMock, patch
import numpy as np
import cv2
import os
import tempfile
from src.config.config_manager import ConfigManager
from src.crawler.image_crawler import GeneralImageCrawler
from src.processor.video_extractor import extract_video_frames_task
from src.processor.video_queue import VideoImportQueueManager

class TestDataQualityAndSceneChange(unittest.TestCase):
    def setUp(self):
        self.config_data = {
            "crawler.download_chunk_size": 1024,
            "crawler.security.max_html_bytes": 1024 * 1024,
            "crawler.security.max_image_bytes": 1024 * 1024,
            "crawler.security.max_video_bytes": 1024 * 1024,
            "crawler.security.max_redirects": 3,
            "crawler.security.allow_private_networks": False,
            "crawler.security.allowed_ports": [80, 443],
            "crawler.headers": {"User-Agent": "TestUA"},
            "crawler.timeout_seconds": 5,
            "crawler.delay_seconds": 0.0,
            "crawler.max_retries": 1,
            "crawler.allowed_image_extensions": [".jpg", ".png"],
            "crawler.allowed_video_extensions": [".mp4"],
            "crawler.content_hash_dedup.enabled": False,
            "crawler.content_hash_dedup.chunk_size_bytes": 1048576,
            "crawler.content_hash_index_path": "",
            "crawler.quality_filter.enabled": True,
            "crawler.quality_filter.min_width": 100,
            "crawler.quality_filter.min_height": 100,
            "crawler.quality_filter.max_aspect_ratio": 5.0,
            "crawler.quality_filter.blur_threshold": 50.0,
            "crawler.quality_filter.entropy_threshold": 2.0,
            "crawler.quality_filter.mode": "standard",
            "crawler.quality_filter.modes.illustration.max_aspect_ratio": 12.0,
            "crawler.quality_filter.modes.illustration.blur_threshold": 0.0,
            "crawler.quality_filter.modes.illustration.entropy_threshold": 0.25,
        }
        self.mock_config = MagicMock(spec=ConfigManager)
        self.mock_config.get.side_effect = lambda key, default=None: self.config_data.get(key, default)
        
        # 创建临时目录放测试图片
        self.test_dir = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.test_dir.cleanup()

    def test_image_quality_check_dimension(self):
        crawler = GeneralImageCrawler(self.mock_config)

        # 1. 正常图片 (200x200，带有一些高斯噪点以增加信息熵和清晰度)
        pass_img = np.random.randint(0, 255, (200, 200, 3), dtype=np.uint8)
        pass_path = os.path.join(self.test_dir.name, "pass.png")
        cv2.imwrite(pass_path, pass_img)
        self.assertTrue(crawler._check_image_quality(pass_path))

        # 2. 尺寸过小图片 (50x50)
        small_img = np.random.randint(0, 255, (50, 50, 3), dtype=np.uint8)
        small_path = os.path.join(self.test_dir.name, "small.png")
        cv2.imwrite(small_path, small_img)
        self.assertFalse(crawler._check_image_quality(small_path))

        # 3. 宽高比过大图片 (1000x50)
        skewed_img = np.random.randint(0, 255, (50, 1000, 3), dtype=np.uint8)
        skewed_path = os.path.join(self.test_dir.name, "skewed.png")
        cv2.imwrite(skewed_path, skewed_img)
        self.assertFalse(crawler._check_image_quality(skewed_path))

    def test_image_quality_check_blur_and_entropy(self):
        crawler = GeneralImageCrawler(self.mock_config)

        # 1. 清晰且高信息熵的丰富纹理图
        fine_img = np.random.randint(0, 255, (200, 200, 3), dtype=np.uint8)
        fine_path = os.path.join(self.test_dir.name, "fine.png")
        cv2.imwrite(fine_path, fine_img)
        self.assertTrue(crawler._check_image_quality(fine_path))

        # 2. 模糊图 (对高熵图应用大内核高斯模糊)
        blurry_img = cv2.GaussianBlur(fine_img, (25, 25), 0)
        blurry_path = os.path.join(self.test_dir.name, "blurry.png")
        cv2.imwrite(blurry_path, blurry_img)
        self.assertFalse(crawler._check_image_quality(blurry_path))

        # 3. 纯色低熵图 (全白)
        solid_img = np.ones((200, 200, 3), dtype=np.uint8) * 255
        solid_path = os.path.join(self.test_dir.name, "solid.png")
        cv2.imwrite(solid_path, solid_img)
        self.assertFalse(crawler._check_image_quality(solid_path))

    def test_illustration_quality_mode_allows_low_entropy_line_art(self):
        line_art = np.ones((200, 200, 3), dtype=np.uint8) * 255
        cv2.rectangle(line_art, (40, 40), (160, 160), (0, 0, 0), 3)
        cv2.line(line_art, (50, 120), (150, 80), (0, 0, 0), 2)
        line_art_path = os.path.join(self.test_dir.name, "line_art.png")
        cv2.imwrite(line_art_path, line_art)

        default_crawler = GeneralImageCrawler(self.mock_config)
        self.assertFalse(default_crawler._check_image_quality(line_art_path))

        illustration_config_data = dict(self.config_data)
        illustration_config_data["crawler.quality_filter.mode"] = "illustration"
        illustration_config = MagicMock(spec=ConfigManager)
        illustration_config.get.side_effect = (
            lambda key, default=None: illustration_config_data.get(key, default)
        )

        illustration_crawler = GeneralImageCrawler(illustration_config)
        self.assertTrue(illustration_crawler._check_image_quality(line_art_path))

    @patch("cv2.VideoCapture")
    def test_scene_change_extraction(self, mock_vc):
        # 模拟 cv2.VideoCapture 的行为
        mock_cap = MagicMock()
        mock_vc.return_value = mock_cap
        mock_cap.isOpened.return_value = True
        mock_cap.get.side_effect = lambda prop: {
            cv2.CAP_PROP_FPS: 25.0,
            cv2.CAP_PROP_FRAME_WIDTH: 320.0,
            cv2.CAP_PROP_FRAME_HEIGHT: 240.0
        }.get(prop, 0.0)

        # 构建帧队列：帧 1 (全红)，帧 2 (全红)，帧 3 (全蓝，场景突变)
        frame1 = np.zeros((240, 320, 3), dtype=np.uint8)
        frame1[:, :, 2] = 255 # RGB中R为255，即BGR中B=0, G=0, R=255
        
        frame2 = frame1.copy()
        
        frame3 = np.zeros((240, 320, 3), dtype=np.uint8)
        frame3[:, :, 0] = 255 # BGR中B=255
        
        # mock cap.read() 行为
        mock_cap.read.side_effect = [
            (True, frame1),
            (True, frame2),
            (True, frame3),
            (False, None)
        ]

        # 创建一个空文件以绕过 exists 检查
        dummy_video_path = os.path.join(self.test_dir.name, "test_video.mp4")
        with open(dummy_video_path, "wb") as f:
            f.write(b"")

        # 运行场景抽帧任务 (sample_rate=25，即每一帧都检测)
        with patch("cv2.imwrite") as mock_write:
            imported_images = extract_video_frames_task(
                video_path=dummy_video_path,
                sample_rate=25.0,
                method="scene",
                motion_threshold=5.0,
                raw_dir=self.test_dir.name,
                max_extract_limit=10,
                scene_threshold=0.5
            )
            # 应抽取 1 帧 (仅第三帧发生突变存储，第一帧建立基准不保存)
            self.assertEqual(len(imported_images), 1)
            self.assertEqual(mock_write.call_count, 1)
