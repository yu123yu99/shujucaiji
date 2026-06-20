import os
import tarfile
import json
import shutil
import io
import zipfile
from typing import List, Dict, Any
from src.exporter.base_exporter import BaseDatasetExporter

class WebDatasetExporter(BaseDatasetExporter):
    """
    WebDataset 格式数据集导出插件。
    将图像和关联标注以 tar 包分卷形式进行打包，便于分布式/流式深度学习训练。
    """
    
    def export(self) -> str:
        temp_dir = self._make_temp_export_dir("webdataset")
        wds_dir = os.path.join(temp_dir, "webdataset_export")
        os.makedirs(wds_dir, exist_ok=True)

        # 1. 查询所有图像
        try:
            images = list(self.db.get_all_images(include_missing=False))
        except TypeError:
            images = list(self.db.get_all_images())

        # 读取配置中的 shard 大小限制 (MB)
        max_shard_size_bytes = int(self.config.get("export.webdataset.max_shard_size_mb", 100)) * 1024 * 1024

        # 获取所有图像并随机划分
        splits = self._get_dataset_splits(images)

        for split_name, split_images in splits.items():
            if not split_images:
                continue
            split_subdir = os.path.join(wds_dir, split_name)
            os.makedirs(split_subdir, exist_ok=True)
            
            shard_idx = 0
            tar_path = os.path.join(split_subdir, f"shard_{shard_idx:06d}.tar")
            tar_obj = tarfile.open(tar_path, "w")
            tar_size = 0

            for idx, img_info in enumerate(split_images):
                image_id = img_info["id"]
                local_path = img_info["local_path"]
                if not os.path.exists(local_path):
                    continue

                # 查询关联标注
                anns = self.db.get_annotations_for_image(image_id)
                
                # 样本的基础 key
                sample_key = f"sample_{image_id:08d}"
                
                # A. 写入图片文件
                _, ext = os.path.splitext(img_info["filename"])
                ext = ext.lower() or ".jpg"
                img_tar_name = f"{sample_key}{ext}"
                
                # 获取图片字节大小
                img_size = os.path.getsize(local_path)
                
                # 判断是否需要切 shard
                if tar_size + img_size > max_shard_size_bytes and idx > 0:
                    tar_obj.close()
                    shard_idx += 1
                    tar_path = os.path.join(split_subdir, f"shard_{shard_idx:06d}.tar")
                    tar_obj = tarfile.open(tar_path, "w")
                    tar_size = 0
                
                tar_obj.add(local_path, arcname=img_tar_name)
                tar_size += img_size

                # B. 写入文本标注（所有的标签拼接，或 caption）
                label_texts = []
                for ann in anns:
                    if ann.get("annotation_type") == "caption":
                        if ann.get("text_payload"):
                            label_texts.append(ann.get("text_payload"))
                    elif ann.get("label"):
                        label_texts.append(ann["label"])
                
                txt_content = "\n".join(label_texts).encode("utf-8")
                txt_tar_name = f"{sample_key}.txt"
                
                txt_info = tarfile.TarInfo(name=txt_tar_name)
                txt_info.size = len(txt_content)
                tar_obj.addfile(txt_info, io.BytesIO(txt_content))
                tar_size += len(txt_content)

                # C. 写入结构化 JSON 标注
                json_content = json.dumps({
                    "image_id": image_id,
                    "filename": img_info["filename"],
                    "annotations": anns
                }, ensure_ascii=False).encode("utf-8")
                json_tar_name = f"{sample_key}.json"
                
                json_info = tarfile.TarInfo(name=json_tar_name)
                json_info.size = len(json_content)
                tar_obj.addfile(json_info, io.BytesIO(json_content))
                tar_size += len(json_content)

            tar_obj.close()

        # 2. 打包为最终 ZIP
        try:
            with self._atomic_export_zip_paths("webdataset") as (
                temp_zip_path,
                zip_path,
            ):
                with zipfile.ZipFile(temp_zip_path, 'w', zipfile.ZIP_DEFLATED) as zip_file:
                    for root, _, files in os.walk(wds_dir):
                        for file in files:
                            file_path = os.path.join(root, file)
                            rel_path = os.path.relpath(file_path, wds_dir)
                            zip_file.write(file_path, rel_path)
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)

        return zip_path
