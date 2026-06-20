import os
import shutil
import zipfile
import json
from src.exporter.base_exporter import BaseDatasetExporter

class HuggingFaceDatasetExporter(BaseDatasetExporter):
    """
    HuggingFace 格式数据集导出插件。
    将已标注图片打包为标准的 ImageFolder 目录结构（自动划分为 train/validation/test 并生成对应的 metadata.jsonl 描述）。
    全面支持大模型、多模态图文对（VQA, Caption, 标签分类）微调训练。
    """
    
    def export(self) -> str:
        temp_dir = self._make_temp_export_dir("huggingface")
        hf_dir = os.path.join(temp_dir, "huggingface_export")
        os.makedirs(hf_dir, exist_ok=True)

        # 1. 收集所有有效图片
        all_images = self.db.get_all_images()
        valid_images = []

        for img_info in all_images:
            image_id = img_info["id"]
            local_path = img_info["local_path"]
            if not os.path.exists(local_path):
                continue

            anns = self.db.get_annotations_for_image(image_id)
            if not anns:
                continue
            valid_images.append(img_info)

        # 2. 数据集划分
        splits = self._get_dataset_splits(valid_images)

        # 映射划分为 HuggingFace 期望的标准名称（train, validation, test）
        split_mapping = {
            "train": "train",
            "val": "validation",
            "test": "test"
        }

        # 3. 遍历每个划分输出
        for raw_split, split_imgs in splits.items():
            if not split_imgs:
                continue
            
            hf_split_name = split_mapping.get(raw_split, raw_split)
            split_dir = os.path.join(hf_dir, hf_split_name)
            images_dir = os.path.join(split_dir, "images")
            os.makedirs(images_dir, exist_ok=True)

            metadata_path = os.path.join(split_dir, "metadata.jsonl")

            with open(metadata_path, "w", encoding="utf-8") as f_meta:
                for img_info in split_imgs:
                    image_id = img_info["id"]
                    local_path = img_info["local_path"]
                    filename = img_info["filename"]

                    # 拷贝图片到该划分下的 images 目录
                    shutil.copy(local_path, os.path.join(images_dir, filename))

                    # 提取标注
                    anns = self.db.get_annotations_for_image(image_id)
                    caption_val = None
                    vqa_list = []
                    tags_list = []

                    for ann in anns:
                        ann_type = ann["annotation_type"]
                        label = ann["label"]
                        text_payload = ann.get("text_payload")

                        payload_data = None
                        if text_payload:
                            try:
                                payload_data = json.loads(text_payload)
                            except Exception:
                                payload_data = text_payload

                        if ann_type == "caption":
                            caption_val = text_payload or label
                        elif ann_type == "vqa":
                            if isinstance(payload_data, dict):
                                vqa_list.append(payload_data)
                            else:
                                vqa_list.append({"question": label, "answer": text_payload})
                        elif ann_type == "multi_classification":
                            if isinstance(payload_data, list):
                                tags_list.extend(payload_data)
                            else:
                                tags_list.append(label)
                        elif ann_type == "classification":
                            tags_list.append(label)

                    texts_to_join = []
                    if caption_val:
                        texts_to_join.append(caption_val)
                    for vqa in vqa_list:
                        q = vqa.get("question", "")
                        a = vqa.get("answer", "")
                        texts_to_join.append(f"Question: {q} Answer: {a}")
                    if tags_list:
                        texts_to_join.append("Tags: " + ", ".join(tags_list))

                    if not texts_to_join:
                        labels = [a["label"] for a in anns if a.get("label")]
                        if labels:
                            texts_to_join.append(", ".join(set(labels)))

                    text_str = "\n".join(texts_to_join) if texts_to_join else ""

                    meta_record = {
                        "file_name": f"images/{filename}",
                        "text": text_str
                    }
                    if caption_val:
                        meta_record["caption"] = caption_val
                    if vqa_list:
                        meta_record["vqa"] = vqa_list
                    if tags_list:
                        meta_record["tags"] = list(set(tags_list))

                    f_meta.write(json.dumps(meta_record, ensure_ascii=False) + "\n")

        # 4. 打包为 ZIP
        try:
            with self._atomic_export_zip_paths("huggingface") as (
                temp_zip_path,
                zip_path,
            ):
                with zipfile.ZipFile(temp_zip_path, 'w', zipfile.ZIP_DEFLATED) as zip_file:
                    for root, _, files in os.walk(hf_dir):
                        for file in files:
                            file_path = os.path.join(root, file)
                            rel_path = os.path.relpath(file_path, hf_dir)
                            zip_file.write(file_path, rel_path)
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)
            
        return zip_path
