import unittest
from unittest.mock import MagicMock
import os
import json
import tempfile
import tarfile
import zipfile
import yaml
from src.config.config_manager import ConfigManager
from src.db.db_manager import DBManager
from src.exporter.webdataset_exporter import WebDatasetExporter
from src.exporter.yolo_exporter import YoloDatasetExporter

class TestWebDatasetAndSplitting(unittest.TestCase):
    def setUp(self):
        self.temp_export_base = tempfile.TemporaryDirectory()
        self.config_data = {
            "storage.export_dir": self.temp_export_base.name,
            "storage.export_temp_dir": os.path.join(self.temp_export_base.name, "temp"),
            "export.archive_temp_suffix": ".partial",
            "export.split_ratio.train": 0.6,
            "export.split_ratio.val": 0.2,
            "export.split_ratio.test": 0.2,
            "export.random_seed": 42,
            "export.webdataset.max_shard_size_mb": 1,
            "database.export_chunk_size": 10
        }
        self.mock_config = MagicMock(spec=ConfigManager)
        self.mock_config.get.side_effect = lambda key, default=None: self.config_data.get(key, default)
        
        self.mock_db = MagicMock(spec=DBManager)
        self.temp_data_dir = tempfile.TemporaryDirectory()
        
        # 创建 10 张模拟图片
        self.mock_images = []
        for i in range(10):
            img_path = os.path.join(self.temp_data_dir.name, f"mock_image_{i}.jpg")
            with open(img_path, "wb") as f:
                f.write(f"fake_image_bytes_{i}".encode("utf-8"))
            self.mock_images.append({
                "id": i + 100,
                "filename": f"mock_image_{i}.jpg",
                "local_path": img_path
            })

    def tearDown(self):
        self.temp_export_base.cleanup()
        self.temp_data_dir.cleanup()

    def test_webdataset_export_flow(self):
        self.mock_db.get_all_images.return_value = self.mock_images
        
        # 给每张图构造两个标注：一个caption，一个detection
        def get_anns(image_id):
            return [
                {
                    "annotation_type": "caption",
                    "label": f"label_caption_{image_id}",
                    "text_payload": f"This is description for image {image_id}",
                },
                {
                    "annotation_type": "detection",
                    "label": "car",
                    "box": [0.1, 0.1, 0.5, 0.5]
                }
            ]
        self.mock_db.get_annotations_for_image.side_effect = get_anns

        # 实例化 WebDatasetExporter 并执行导出
        exporter = WebDatasetExporter(self.mock_config, self.mock_db)
        zip_path = exporter.export()

        self.assertTrue(os.path.exists(zip_path))
        self.assertTrue(zip_path.endswith(".zip"))

        # 解压并验证结构
        extract_dir = os.path.join(self.temp_export_base.name, "extracted_wds")
        os.makedirs(extract_dir, exist_ok=True)
        with zipfile.ZipFile(zip_path, 'r') as zip_ref:
            zip_ref.extractall(extract_dir)

        # 检查是否包含 train, val, test 子目录
        for split in ["train", "val", "test"]:
            split_dir = os.path.join(extract_dir, split)
            self.assertTrue(os.path.exists(split_dir))
            
            # 里面应有 shard_000000.tar
            tar_path = os.path.join(split_dir, "shard_000000.tar")
            self.assertTrue(os.path.exists(tar_path))
            
            # 解包 tar 检查内容
            with tarfile.open(tar_path, "r") as tar:
                members = tar.getnames()
                self.assertTrue(any(m.endswith(".jpg") for m in members))
                self.assertTrue(any(m.endswith(".txt") for m in members))
                self.assertTrue(any(m.endswith(".json") for m in members))

    def test_yolo_splitting_export_flow(self):
        self.mock_db.get_all_images.return_value = self.mock_images
        
        # 只生成 detection 标注
        def get_anns(image_id):
            return [
                {
                    "annotation_type": "detection",
                    "label": "car",
                    "box": [0.1, 0.1, 0.5, 0.5]
                }
            ]
        self.mock_db.get_annotations_for_image.side_effect = get_anns

        # 导出 YOLO 数据集
        exporter = YoloDatasetExporter(self.mock_config, self.mock_db)
        zip_path = exporter.export()

        self.assertTrue(os.path.exists(zip_path))

        extract_dir = os.path.join(self.temp_export_base.name, "extracted_yolo")
        os.makedirs(extract_dir, exist_ok=True)
        with zipfile.ZipFile(zip_path, 'r') as zip_ref:
            zip_ref.extractall(extract_dir)

        # 验证 dataset.yaml 是否存在
        yaml_path = os.path.join(extract_dir, "dataset.yaml")
        self.assertTrue(os.path.exists(yaml_path))
        with open(yaml_path, "r", encoding="utf-8") as f:
            data_yaml = yaml.safe_load(f)

        self.assertEqual(data_yaml["nc"], 1)
        self.assertEqual(data_yaml["names"], ["car"])
        self.assertEqual(data_yaml["train"], "images/train")

        # 验证图像和标签路径的结构
        self.assertTrue(os.path.exists(os.path.join(extract_dir, "images", "train")))
        self.assertTrue(os.path.exists(os.path.join(extract_dir, "labels", "train")))

    def test_coco_splitting_export_flow(self):
        from src.exporter.coco_exporter import CocoDatasetExporter
        self.mock_db.get_all_images.return_value = self.mock_images
        self.mock_db.get_annotations_for_image.return_value = [
            {
                "annotation_type": "detection",
                "label": "car",
                "box": [0.1, 0.1, 0.5, 0.5]
            }
        ]
        exporter = CocoDatasetExporter(self.mock_config, self.mock_db)
        zip_path = exporter.export()
        self.assertTrue(os.path.exists(zip_path))

        extract_dir = os.path.join(self.temp_export_base.name, "extracted_coco")
        os.makedirs(extract_dir, exist_ok=True)
        with zipfile.ZipFile(zip_path, 'r') as zip_ref:
            zip_ref.extractall(extract_dir)

        # 检查 instances_train.json
        instances_train_path = os.path.join(extract_dir, "annotations", "instances_train.json")
        self.assertTrue(os.path.exists(instances_train_path))
        with open(instances_train_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        self.assertTrue(len(data["images"]) > 0)
        self.assertTrue(data["images"][0]["file_name"].startswith("images/train/"))

    def test_vlm_splitting_export_flow(self):
        from src.exporter.vlm_exporter import VLMDatasetExporter
        self.mock_db.get_all_images.return_value = self.mock_images
        self.mock_db.get_annotations_for_image.return_value = [
            {
                "annotation_type": "caption",
                "label": "caption",
                "text_payload": "A mock caption text"
            }
        ]
        exporter = VLMDatasetExporter(self.mock_config, self.mock_db)
        zip_path = exporter.export()
        self.assertTrue(os.path.exists(zip_path))

        extract_dir = os.path.join(self.temp_export_base.name, "extracted_vlm")
        os.makedirs(extract_dir, exist_ok=True)
        with zipfile.ZipFile(zip_path, 'r') as zip_ref:
            zip_ref.extractall(extract_dir)

        # 检查 dataset_llava_train.json 和 dataset_sharegpt_train.json
        self.assertTrue(os.path.exists(os.path.join(extract_dir, "dataset_llava_train.json")))
        self.assertTrue(os.path.exists(os.path.join(extract_dir, "dataset_sharegpt_train.json")))
