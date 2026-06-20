import unittest
from unittest.mock import MagicMock, patch
import os
import json
import tempfile
import shutil

from src.config.config_manager import ConfigManager
from src.db.db_manager import DBManager
from src.exporter.vlm_exporter import VLMDatasetExporter

class TestVLMDatasetExport(unittest.TestCase):
    def setUp(self):
        # 1. 构造测试配置字典，指定临时的导出目录
        self.temp_export_base = tempfile.TemporaryDirectory()
        self.config_data = {
            "storage.export_dir": self.temp_export_base.name,
            "storage.export_temp_dir": os.path.join(self.temp_export_base.name, "temp"),
            "export.archive_temp_suffix": ".partial",
            "models.api.prompts.default_export_caption_prompt": "Describe this image in detail.",
            "export.split_ratio.train": 1.0,
            "export.split_ratio.val": 0.0,
            "export.split_ratio.test": 0.0,
            "export.random_seed": 42
        }
        self.mock_config = MagicMock(spec=ConfigManager)
        self.mock_config.get.side_effect = lambda key, default=None: self.config_data.get(key, default)
        
        self.mock_db = MagicMock(spec=DBManager)
        
        # 建立临时的数据目录
        self.temp_data_dir = tempfile.TemporaryDirectory()
        
    def tearDown(self):
        self.temp_export_base.cleanup()
        self.temp_data_dir.cleanup()

    def test_vlm_dataset_export_flow(self):
        # 2. 模拟数据库 of 图像数据
        mock_img_path = os.path.join(self.temp_data_dir.name, "mock_image.jpg")
        with open(mock_img_path, "wb") as f:
            f.write(b"fake_image_bytes")
            
        self.mock_db.get_all_images.return_value = [
            {
                "id": 42,
                "filename": "mock_image.jpg",
                "local_path": mock_img_path
            }
        ]

        # 3. 模拟图像关联的 Caption 与 VQA 标注
        # 遵循已对齐的格式：VQA 提问存入 label，回答存入 text_payload
        self.mock_db.get_annotations_for_image.return_value = [
            {
                "annotation_type": "caption",
                "label": "caption",
                "text_payload": "A close-up photograph of a vintage red sports car parked on a gravel driveway.",
                "updated_at": "2026-06-15T10:00:00Z"
            },
            {
                "annotation_type": "vqa",
                "label": "What color is the car?",
                "text_payload": "Red",
                "updated_at": "2026-06-15T10:05:00Z"
            }
        ]

        # 4. 运行导出策略器
        exporter = VLMDatasetExporter(self.mock_config, self.mock_db)
        zip_path = exporter.export()

        # 5. 断言打包的 ZIP 压缩包已成功输出在配置的目标目录下
        self.assertTrue(os.path.exists(zip_path))
        self.assertTrue(zip_path.endswith(".zip"))
        self.assertTrue(zip_path.startswith(self.temp_export_base.name))

        # 6. 解压 ZIP 压缩包并验证内部数据集 JSON 的语法和多轮会话结构是否规范
        extract_dir = os.path.join(self.temp_export_base.name, "extracted_test")
        os.makedirs(extract_dir, exist_ok=True)
        
        import zipfile
        with zipfile.ZipFile(zip_path, 'r') as zip_ref:
            zip_ref.extractall(extract_dir)

        # 验证解压后图片是否成功拷入 images 目录
        self.assertTrue(os.path.exists(os.path.join(extract_dir, "images", "train", "mock_image.jpg")))

        # 验证 LLaVA 数据集格式
        llava_json_path = os.path.join(extract_dir, "dataset_llava_train.json")
        self.assertTrue(os.path.exists(llava_json_path))
        with open(llava_json_path, "r", encoding="utf-8") as f:
            llava_data = json.load(f)
            
        self.assertEqual(len(llava_data), 1)
        item = llava_data[0]
        self.assertEqual(item["id"], "img_42")
        self.assertEqual(item["image"], "images/train/mock_image.jpg")
        
        # 验证多轮对话格式（两组问答，共4条对话）
        convs = item["conversations"]
        self.assertEqual(len(convs), 4)
        
        # 首个 Query 最前部应当插入 <image> 占位符
        self.assertEqual(convs[0]["from"], "human")
        self.assertEqual(convs[0]["value"], "<image>\nDescribe this image in detail.")
        self.assertEqual(convs[1]["from"], "gpt")
        self.assertEqual(convs[1]["value"], "A close-up photograph of a vintage red sports car parked on a gravel driveway.")
        
        self.assertEqual(convs[2]["from"], "human")
        self.assertEqual(convs[2]["value"], "What color is the car?")
        self.assertEqual(convs[3]["from"], "gpt")
        self.assertEqual(convs[3]["value"], "Red")

        # 验证 ShareGPT 数据集格式
        sharegpt_json_path = os.path.join(extract_dir, "dataset_sharegpt_train.json")
        self.assertTrue(os.path.exists(sharegpt_json_path))
        with open(sharegpt_json_path, "r", encoding="utf-8") as f:
            sharegpt_data = json.load(f)
            
        self.assertEqual(len(sharegpt_data), 1)
        sg_item = sharegpt_data[0]
        self.assertEqual(sg_item["id"], "img_42")
        sg_convs = sg_item["conversations"]
        self.assertEqual(len(sg_convs), 4)
        # 首个 Query 最尾部应当附加 <image> 占位符
        self.assertEqual(sg_convs[0]["from"], "human")
        self.assertEqual(sg_convs[0]["value"], "Describe this image in detail.\n<image>")
        self.assertEqual(sg_convs[1]["from"], "gpt")
        self.assertEqual(sg_convs[2]["from"], "human")
        self.assertEqual(sg_convs[2]["value"], "What color is the car?")
        self.assertEqual(sg_convs[3]["from"], "gpt")
        self.assertEqual(sg_convs[3]["value"], "Red")
