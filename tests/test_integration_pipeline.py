#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
一键式数据集流水线测试套件。
测试通用流水线服务 (PipelineCoordinator) 以及 API 端点。
"""
import os
import json
import tempfile
import unittest
from unittest.mock import MagicMock, patch
import numpy as np
import cv2

from fastapi.testclient import TestClient
from main import app
from src.config.config_manager import ConfigManager
from src.db.db_manager import DBManager
from src.integration.pipeline_coordinator import PipelineCoordinator

class TestIntegrationPipeline(unittest.TestCase):
    def setUp(self):
        self.config = ConfigManager()
        self.db = DBManager(self.config)
        
        # 建立临时的文件目录用于存放测试生成的文件
        self.temp_dir = tempfile.TemporaryDirectory()
        self.config.set("storage.raw_data_dir", self.temp_dir.name)
        self.config.set("storage.export_dir", os.path.join(self.temp_dir.name, "exports"))
        self.config.set("storage.export_temp_dir", os.path.join(self.temp_dir.name, "temp_exports"))
        self.config.set("storage.pipeline_manifest_dir", os.path.join(self.temp_dir.name, "pipeline_manifests"))
        self.config.set("storage.dataset_version_dir", os.path.join(self.temp_dir.name, "dataset_versions"))
        self.config.set("dataset_versions.training_ready_min_samples", 1)
        self.config.set("dataset_versions.status_key_prefix", "dataset_version_")

    def tearDown(self):
        self.temp_dir.cleanup()

    @patch("src.crawler.image_crawler.GeneralImageCrawler.crawl_with_diagnostics")
    @patch("src.inference.api_adapter.APIModelAdapter.predict_caption")
    def test_pipeline_coordinator_flow(self, mock_predict_caption, mock_crawl):
        # 1. 模拟抓取结果
        mock_image_filename = "test_pipeline_image.jpg"
        mock_image_path = os.path.join(self.temp_dir.name, mock_image_filename)
        
        # 创建一张真实的物理测试图片，确保 cv2 可以正常读取它
        test_img = np.zeros((100, 100, 3), dtype=np.uint8)
        cv2.imwrite(mock_image_path, test_img)
        
        mock_crawl.return_value = {
            "saved_paths": [mock_image_path],
            "assets": []
        }
        
        # 2. 模拟自动标注结果
        mock_predict_caption.return_value = "A dark background with nothing in it."

        # 3. 运行流水线协调器
        coordinator = PipelineCoordinator(self.config, self.db)
        
        task_id = "test-pipeline-task-id"
        prelabel_configs = {
            "task_type": "caption",
            "prompt": "Describe the test image."
        }
        
        result = coordinator.run_pipeline(
            task_id=task_id,
            url="http://example.com/test-pipeline",
            media_type="image",
            max_count=2,
            pipeline_configs=None,
            prelabel_configs=prelabel_configs,
            export_format="coco"  # 测试一键式打包导出为 COCO 格式
        )
        
        # 4. 验证执行结果
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["saved_count"], 1)
        self.assertIsNotNone(result["download_url"])
        
        # 验证图片已入库
        images_in_db = self.db.get_all_images()
        self.assertTrue(len(images_in_db) >= 1)
        
        # 验证标注信息已被保存
        image_id = images_in_db[0]["id"]
        annotations = self.db.get_annotations_for_image(image_id)
        self.assertTrue(len(annotations) >= 1)
        self.assertEqual(annotations[0]["annotation_type"], "caption")
        self.assertEqual(annotations[0]["text_payload"], "A dark background with nothing in it.")

        manifest_value = self.db.get_system_status(f"pipeline_manifest_{task_id}")
        self.assertIsNotNone(manifest_value)
        manifest = json.loads(manifest_value)
        self.assertEqual(manifest["task_id"], task_id)
        self.assertEqual(manifest["status"], "completed")
        self.assertEqual(manifest["source"]["url"], "http://example.com/test-pipeline")
        self.assertEqual(manifest["source"]["media_type"], "image")
        self.assertEqual(manifest["request"]["max_count"], 2)
        self.assertEqual(manifest["request"]["prelabel"]["task_type"], "caption")
        self.assertNotIn("prompt", manifest["request"]["prelabel"])
        self.assertEqual(manifest["summary"]["saved_count"], 1)
        self.assertEqual(manifest["summary"]["export_format"], "coco")
        self.assertEqual(manifest["artifacts"]["export"]["format"], "coco")
        self.assertTrue(manifest["artifacts"]["export"]["path"].endswith(".zip"))
        self.assertEqual(len(manifest["samples"]), 1)
        self.assertEqual(manifest["samples"][0]["image_id"], image_id)
        self.assertEqual(manifest["samples"][0]["local_path"], mock_image_path)
        self.assertEqual(manifest["samples"][0]["status"], "labeled")
        self.assertTrue(
            any(stage["name"] == "export" and stage["status"] == "completed" for stage in manifest["stages"])
        )
        manifest_path = os.path.join(self.config.get("storage.pipeline_manifest_dir"), f"{task_id}.json")
        self.assertTrue(os.path.exists(manifest_path))

    @patch("src.crawler.image_crawler.GeneralImageCrawler.crawl_with_diagnostics")
    @patch("src.inference.api_adapter.APIModelAdapter.predict_caption")
    def test_pipeline_api_endpoint(self, mock_predict_caption, mock_crawl):
        # 1. 模拟数据抓取和 AI 标注
        mock_image_filename = "test_api_image.jpg"
        mock_image_path = os.path.join(self.temp_dir.name, mock_image_filename)
        test_img = np.zeros((100, 100, 3), dtype=np.uint8)
        cv2.imwrite(mock_image_path, test_img)
        
        mock_crawl.return_value = {
            "saved_paths": [mock_image_path],
            "assets": []
        }
        mock_predict_caption.return_value = "An API test image description."

        # 2. 通过 TestClient 请求 API 端点
        client = TestClient(app)
        
        payload = {
            "url": "http://example.com/api-test",
            "media_type": "image",
            "max_count": 1,
            "prelabel_configs": {
                "task_type": "caption",
                "prompt": "Test Prompt"
            },
            "export_format": "yolo"
        }
        
        response = client.post("/api/integration/run-pipeline", json=payload)
        self.assertEqual(response.status_code, 200)
        
        res_data = response.json()
        self.assertEqual(res_data["status"], "success")
        self.assertIn("task_id", res_data)
        
        task_id = res_data["task_id"]
        
        # 3. 轮询获取后台运行状态
        status_response = client.get(f"/api/integration/run-pipeline/status?task_id={task_id}")
        self.assertEqual(status_response.status_code, 200)
        status_data = status_response.json()
        self.assertIn("status", status_data)
        self.assertIn("progress", status_data)

        manifest_response = client.get(f"/api/integration/run-pipeline/manifest?task_id={task_id}")
        self.assertEqual(manifest_response.status_code, 200)
        manifest_data = manifest_response.json()
        self.assertEqual(manifest_data["task_id"], task_id)
        self.assertEqual(manifest_data["source"]["media_type"], "image")
        self.assertEqual(manifest_data["request"]["prelabel"]["task_type"], "caption")
        self.assertNotIn("prompt", manifest_data["request"]["prelabel"])

        version_response = client.post(
            "/api/integration/dataset-versions/from-pipeline",
            json={
                "task_id": task_id,
                "name": "api-pipeline-yolo-v1",
                "description": "Snapshot generated from the API integration test."
            }
        )
        self.assertEqual(version_response.status_code, 200)
        version_data = version_response.json()
        self.assertEqual(version_data["source_task_id"], task_id)
        self.assertEqual(version_data["name"], "api-pipeline-yolo-v1")
        self.assertEqual(version_data["summary"]["sample_count"], 1)
        self.assertEqual(version_data["summary"]["export_format"], "yolo")
        self.assertTrue(version_data["training_ready"])
        self.assertTrue(version_data["artifacts"]["export"]["path"].endswith(".zip"))
        self.assertTrue(os.path.exists(version_data["version_path"]))
        self.assertNotIn("prompt", json.dumps(version_data, ensure_ascii=False))

        get_version_response = client.get(
            f"/api/integration/dataset-versions/{version_data['version_id']}"
        )
        self.assertEqual(get_version_response.status_code, 200)
        self.assertEqual(get_version_response.json()["version_id"], version_data["version_id"])

        list_versions_response = client.get("/api/integration/dataset-versions")
        self.assertEqual(list_versions_response.status_code, 200)
        versions = list_versions_response.json()
        self.assertTrue(any(item["version_id"] == version_data["version_id"] for item in versions))

    @patch("src.inference.api_adapter.APIModelAdapter.predict_caption")
    def test_prelabel_test_endpoint(self, mock_predict_caption):
        # 1. 模拟 AI 大模型打标返回
        mock_predict_caption.return_value = "An elegant rendering of a testing landscape."

        # 创建一张物理测试图
        mock_image_filename = "test_single_prelabel.jpg"
        mock_image_path = os.path.join(self.temp_dir.name, mock_image_filename)
        test_img = np.zeros((100, 100, 3), dtype=np.uint8)
        cv2.imwrite(mock_image_path, test_img)

        # 2. 将图片预先写入临时数据库中
        image_ids = self.db.add_images_batch([
            {"filename": mock_image_filename, "local_path": mock_image_path}
        ])
        self.assertEqual(len(image_ids), 1)
        image_id = image_ids[0]

        # 3. 请求测试探针接口
        client = TestClient(app)
        payload = {
            "image_id": image_id,
            "task_type": "caption",
            "prompt": "Test AI Sandbox Prompt"
        }
        response = client.post("/api/integration/test-prelabel", json=payload)
        self.assertEqual(response.status_code, 200)

        res_data = response.json()
        self.assertEqual(res_data["status"], "success")
        self.assertEqual(res_data["image_id"], image_id)
        self.assertEqual(res_data["task_type"], "caption")
        
        # 验证回显包含我们 mock 的标注文本
        self.assertTrue(len(res_data["annotations"]) > 0)
        self.assertEqual(res_data["annotations"][0]["label"], "caption")
        self.assertEqual(res_data["annotations"][0]["text_payload"], "An elegant rendering of a testing landscape.")
