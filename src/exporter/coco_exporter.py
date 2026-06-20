import os
import shutil
import zipfile
import json
from src.exporter.base_exporter import BaseDatasetExporter

class CocoDatasetExporter(BaseDatasetExporter):
    """
    COCO 格式数据集导出插件。
    将目标检测与实例分割标注转换为标准的 COCO JSON 结构，并按比例划分为 train/val/test。
    """
    
    def export(self) -> str:
        temp_dir = self._make_temp_export_dir("coco")
        coco_dir = os.path.join(temp_dir, "coco_export")
        os.makedirs(coco_dir, exist_ok=True)

        categories_map = {}  # label_name -> id
        cat_id_counter = 1

        # 1. 收集所有有效图片与类别映射
        all_images = self.db.get_all_images()
        valid_images = []

        for img_info in all_images:
            image_id = img_info["id"]
            local_path = img_info["local_path"]
            if not os.path.exists(local_path):
                continue

            anns = self.db.get_annotations_for_image(image_id)
            valid_anns = [a for a in anns if a["annotation_type"] in ["detection", "segmentation"]]
            if not valid_anns:
                continue

            valid_images.append(img_info)

            for ann in valid_anns:
                label = ann["label"]
                if label not in categories_map:
                    categories_map[label] = cat_id_counter
                    cat_id_counter += 1

        # 2. 随机划分数据集
        splits = self._get_dataset_splits(valid_images)

        # 3. 针对不同划分进行导出
        ann_id_counter = 1
        for split_name, split_imgs in splits.items():
            if not split_imgs:
                continue

            split_images_dir = os.path.join(coco_dir, "images", split_name)
            split_annotations_dir = os.path.join(coco_dir, "annotations")
            os.makedirs(split_images_dir, exist_ok=True)
            os.makedirs(split_annotations_dir, exist_ok=True)

            images_list = []
            annotations_list = []

            for img_info in split_imgs:
                image_id = img_info["id"]
                local_path = img_info["local_path"]

                # 拷贝原图到 images/<split_name>/filename
                shutil.copy(local_path, os.path.join(split_images_dir, img_info["filename"]))

                w, h = self._get_image_size(local_path)
                images_list.append({
                    "id": image_id,
                    "file_name": f"images/{split_name}/{img_info['filename']}",
                    "width": w,
                    "height": h
                })

                anns = self.db.get_annotations_for_image(image_id)
                valid_anns = [a for a in anns if a["annotation_type"] in ["detection", "segmentation"]]

                for ann in valid_anns:
                    label = ann["label"]
                    cat_id = categories_map[label]

                    abs_xmin, abs_ymin, abs_width, abs_height = 0.0, 0.0, 0.0, 0.0
                    if ann.get("box"):
                        ymin, xmin, ymax, xmax = ann["box"]
                        ymin_c = max(0.0, min(1.0, ymin))
                        xmin_c = max(0.0, min(1.0, xmin))
                        ymax_c = max(0.0, min(1.0, ymax))
                        xmax_c = max(0.0, min(1.0, xmax))
                        
                        abs_xmin = xmin_c * w
                        abs_ymin = ymin_c * h
                        abs_width = (xmax_c - xmin_c) * w
                        abs_height = (ymax_c - ymin_c) * h
                    elif ann.get("polygon") and len(ann["polygon"]) > 0:
                        xs = [pt[0] * w for pt in ann["polygon"]]
                        ys = [pt[1] * h for pt in ann["polygon"]]
                        abs_xmin = min(xs)
                        abs_ymin = min(ys)
                        abs_width = max(xs) - abs_xmin
                        abs_height = max(ys) - abs_ymin

                    segmentation_list = []
                    if ann.get("polygon") and len(ann["polygon"]) >= 3 and not self._is_polygon_self_intersecting(ann["polygon"]):
                        flat_poly = []
                        for pt in ann["polygon"]:
                            flat_poly.append(round(pt[0] * w, 2))
                            flat_poly.append(round(pt[1] * h, 2))
                        segmentation_list = [flat_poly]
                    else:
                        flat_poly = [
                            round(abs_xmin, 2), round(abs_ymin, 2),
                            round(abs_xmin + abs_width, 2), round(abs_ymin, 2),
                            round(abs_xmin + abs_width, 2), round(abs_ymin + abs_height, 2),
                            round(abs_xmin, 2), round(abs_ymin + abs_height, 2)
                        ]
                        segmentation_list = [flat_poly]

                    annotations_list.append({
                        "id": ann_id_counter,
                        "image_id": image_id,
                        "category_id": cat_id,
                        "bbox": [round(abs_xmin, 2), round(abs_ymin, 2), round(abs_width, 2), round(abs_height, 2)],
                        "segmentation": segmentation_list,
                        "area": round(abs_width * abs_height, 2),
                        "iscrowd": 0
                    })
                    ann_id_counter += 1

            # 生成对应的 categories JSON
            categories_list = []
            for name, cid in categories_map.items():
                categories_list.append({
                    "id": cid,
                    "name": name,
                    "supercategory": "none"
                })

            final_json_path = os.path.join(split_annotations_dir, f"instances_{split_name}.json")
            with open(final_json_path, "w", encoding="utf-8") as f:
                json.dump({
                    "images": images_list,
                    "annotations": annotations_list,
                    "categories": categories_list
                }, f, ensure_ascii=False, indent=2)

        # 4. 打包 ZIP
        try:
            with self._atomic_export_zip_paths("coco") as (
                temp_zip_path,
                zip_path,
            ):
                with zipfile.ZipFile(temp_zip_path, 'w', zipfile.ZIP_DEFLATED) as zip_file:
                    for root, _, files in os.walk(coco_dir):
                        for file in files:
                            file_path = os.path.join(root, file)
                            rel_path = os.path.relpath(file_path, coco_dir)
                            zip_file.write(file_path, rel_path)
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)
            
        return zip_path
