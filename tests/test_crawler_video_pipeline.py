#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
单元测试：视频爬虫下载落盘与自动抽帧/AI标注 Pipeline 联动链路
"""
import os
import pytest
from unittest.mock import MagicMock, patch
from fastapi.testclient import TestClient
from main import app

client = TestClient(app)

def test_crawler_video_pipeline_linkage():
    mock_saved_path = "data/raw/mock_downloaded_video.mp4"
    
    # 同时 Patch GeneralVideoCrawler 本身，以防它在 __init__ 时去读取测试环境缺少的其他配置导致 int(None) 报错。
    # 同时也 Patch _run_crawler_with_diagnostics 模拟下载，
    # 以及 VideoImportQueueManager.enqueue_task 模拟后台排队抽帧。
    with patch("src.api.routes.crawler.GeneralVideoCrawler") as MockCrawler, \
         patch("src.api.routes.crawler._run_crawler_with_diagnostics") as mock_run_crawler, \
         patch("src.processor.video_queue.VideoImportQueueManager.enqueue_task") as mock_enqueue_task:
         
        mock_run_crawler.return_value = {
            "saved_paths": [mock_saved_path],
            "diagnostics": {"status": "success"}
        }
        
        # 发送具有 auto_extract 联动选项的视频爬取请求
        response = client.post(
            "/api/crawl-video",
            json={
                "url": "https://example.com/stream-video-demo",
                "auto_extract": True,
                "sample_rate": 2.5,
                "method": "motion",
                "motion_threshold": 8.0,
                "auto_prelabel": True,
                "scene_threshold": 0.4,
                "auto_caption": True,
                "auto_vqa": True,
                "vqa_question": "画面中出现了什么颜色的车？"
            }
        )
        
        print("RESPONSE DETAIL:", response.text)
        assert response.status_code == 200
        data = response.json()
        assert data["imported_count"] == 1
        
        # 校验 VideoImportQueueManager.enqueue_task 被成功调用，并且参数正确传递
        mock_enqueue_task.assert_called_once()
        _, kwargs = mock_enqueue_task.call_args
        
        assert kwargs["video_path"] == mock_saved_path
        assert kwargs["sample_rate"] == 2.5
        assert kwargs["method"] == "motion"
        assert kwargs["motion_threshold"] == 8.0
        assert kwargs["auto_prelabel"] is True
        assert kwargs["scene_threshold"] == 0.4
        assert kwargs["auto_caption"] is True
        assert kwargs["auto_vqa"] is True
        assert kwargs["vqa_question"] == "画面中出现了什么颜色的车？"
