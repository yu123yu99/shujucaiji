import os
import json
import shutil
import zipfile
from typing import List, Dict, Any
from src.exporter.base_exporter import BaseDatasetExporter

class VLMDatasetExporter(BaseDatasetExporter):
    """
    多模态视觉语言大模型 (VLM) 数据集导出策略器。
    支持将图片和标注提取并整合为标准的 LLaVA 多轮对话与 ShareGPT 数据集格式，且自动按随机种子和比例划分为 train/val/test。
    """
    def export(self) -> str:
        temp_dir = self._make_temp_export_dir("vlm")
        vlm_dir = os.path.join(temp_dir, "vlm_export")
        os.makedirs(vlm_dir, exist_ok=True)

        # 1. 查询所有有效图像
        try:
            images = list(self.db.get_all_images(include_missing=False))
        except TypeError:
            images = list(self.db.get_all_images())

        valid_images = []
        for img in images:
            image_id = img["id"]
            local_path = img["local_path"]
            if not os.path.exists(local_path):
                continue
            
            anns = self.db.get_annotations_for_image(image_id)
            vlm_anns = [a for a in anns if a.get("annotation_type") in {"caption", "vqa"}]
            if not vlm_anns:
                continue
            valid_images.append(img)

        # 2. 随机划分
        splits = self._get_dataset_splits(valid_images)

        # 预设提示语，绝对不进行任何代码内部硬编码
        default_caption_prompt = self.config.get("models.api.prompts.default_export_caption_prompt", "描述这张图片。")

        # 3. 针对不同划分进行处理
        for split_name, split_imgs in splits.items():
            if not split_imgs:
                continue

            images_dest_dir = os.path.join(vlm_dir, "images", split_name)
            os.makedirs(images_dest_dir, exist_ok=True)

            llava_dataset = []
            sharegpt_dataset = []

            for img in split_imgs:
                image_id = img["id"]
                local_path = img["local_path"]
                filename = img["filename"]

                # 拷贝图片到 ZIP 目录的对应 images 下
                dest_image_path = os.path.join(images_dest_dir, filename)
                shutil.copy2(local_path, dest_image_path)

                # 提取该图片关联的所有 Caption 或 VQA 标注
                anns = self.db.get_annotations_for_image(image_id)
                vlm_anns = [
                    ann for ann in anns
                    if ann.get("annotation_type") in {"caption", "vqa"}
                ]

                # 构建对话
                llava_convs = []
                sharegpt_convs = []
                sorted_anns = sorted(vlm_anns, key=lambda x: x.get("updated_at") or "")

                is_first_node = True
                for ann in sorted_anns:
                    ann_type = ann["annotation_type"]
                    label = ann["label"]
                    text_payload = ann.get("text_payload", "")

                    if ann_type == "caption":
                        question = default_caption_prompt
                        answer = text_payload or label
                    else:  # vqa
                        question = label
                        answer = text_payload

                    if is_first_node:
                        llava_val = f"<image>\n{question}"
                        sharegpt_val = f"{question}\n<image>"
                        is_first_node = False
                    else:
                        llava_val = question
                        sharegpt_val = question

                    llava_convs.extend([
                        {"from": "human", "value": llava_val},
                        {"from": "gpt", "value": answer}
                    ])

                    sharegpt_convs.extend([
                        {"from": "human", "value": sharegpt_val},
                        {"from": "gpt", "value": answer}
                    ])

                llava_dataset.append({
                    "id": f"img_{image_id}",
                    "image": f"images/{split_name}/{filename}",
                    "conversations": llava_convs
                })

                sharegpt_dataset.append({
                    "id": f"img_{image_id}",
                    "conversations": sharegpt_convs
                })

            # 写入对应的 JSON
            llava_json_path = os.path.join(vlm_dir, f"dataset_llava_{split_name}.json")
            sharegpt_json_path = os.path.join(vlm_dir, f"dataset_sharegpt_{split_name}.json")

            with open(llava_json_path, "w", encoding="utf-8") as f:
                json.dump(llava_dataset, f, ensure_ascii=False, indent=2)

            with open(sharegpt_json_path, "w", encoding="utf-8") as f:
                json.dump(sharegpt_dataset, f, ensure_ascii=False, indent=2)

        # 4. 打包为 ZIP
        try:
            with self._atomic_export_zip_paths("vlm") as (
                temp_zip_path,
                zip_output_path,
            ):
                with zipfile.ZipFile(temp_zip_path, 'w', zipfile.ZIP_DEFLATED) as zipf:
                    for root, _, files in os.walk(vlm_dir):
                        for file in files:
                            file_path = os.path.join(root, file)
                            arcname = os.path.relpath(file_path, vlm_dir)
                            zipf.write(file_path, arcname)
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)

        return zip_output_path
