import os
import shutil
import zipfile
import yaml
from src.exporter.base_exporter import BaseDatasetExporter

class YoloDatasetExporter(BaseDatasetExporter):
    """
    YOLO 格式数据集导出插件。
    支持目标检测与实例分割两种子格式导出，并且自动按随机种子和比例划分为 train/val/test。
    """

    def export(self) -> str:
        temp_dir = self._make_temp_export_dir("yolo")
        yolo_dir = os.path.join(temp_dir, "yolo_export")
        os.makedirs(yolo_dir, exist_ok=True)

        all_images = self.db.get_all_images()

        categories_map = {}  # label_name -> index (从 0 开始)
        cat_id_counter = 0

        valid_images = []

        # 1. 建立类别统一序号索引，并收集有效标注的图像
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

        # 2. 随机划分数据集为 train/val/test
        splits = self._get_dataset_splits(valid_images)

        # 3. 分割并写入不同子目录
        for split_name, split_imgs in splits.items():
            if not split_imgs:
                continue

            split_images_dir = os.path.join(yolo_dir, "images", split_name)
            split_labels_dir = os.path.join(yolo_dir, "labels", split_name)
            os.makedirs(split_images_dir, exist_ok=True)
            os.makedirs(split_labels_dir, exist_ok=True)

            for img_info in split_imgs:
                image_id = img_info["id"]
                local_path = img_info["local_path"]

                anns = self.db.get_annotations_for_image(image_id)
                valid_anns = [a for a in anns if a["annotation_type"] in ["detection", "segmentation"]]

                # 拷贝图片到对应划分的 images 目录
                shutil.copy(local_path, os.path.join(split_images_dir, img_info["filename"]))

                # YOLO 标注 txt 路径
                base_name = os.path.splitext(img_info["filename"])[0]
                txt_path = os.path.join(split_labels_dir, f"{base_name}.txt")

                with open(txt_path, "w", encoding="utf-8") as f:
                    for ann in valid_anns:
                        label = ann["label"]
                        class_idx = categories_map[label]

                        # A. 优先判断并导出实例分割 point-set 形式
                        if ann.get("polygon") and len(ann["polygon"]) >= 3 and not self._is_polygon_self_intersecting(ann["polygon"]):
                            pts_str = []
                            for pt in ann["polygon"]:
                                px = max(0.0, min(1.0, pt[0]))
                                py = max(0.0, min(1.0, pt[1]))
                                pts_str.append(f"{px:.6f} {py:.6f}")
                            f.write(f"{class_idx} " + " ".join(pts_str) + "\n")

                        # B. 降级为常规检测框形式
                        elif ann.get("box"):
                            ymin, xmin, ymax, xmax = ann["box"]
                            x_center = (xmin + xmax) / 2.0
                            y_center = (ymin + ymax) / 2.0
                            bbox_w = xmax - xmin
                            bbox_h = ymax - ymin

                            x_center = max(0.0, min(1.0, x_center))
                            y_center = max(0.0, min(1.0, y_center))
                            bbox_w = max(0.0, min(1.0, bbox_w))
                            bbox_h = max(0.0, min(1.0, bbox_h))

                            f.write(f"{class_idx} {x_center:.6f} {y_center:.6f} {bbox_w:.6f} {bbox_h:.6f}\n")

        # 4. 写入 dataset.yaml
        sorted_classes = sorted(categories_map.items(), key=lambda x: x[1])
        class_names = [cls_name for cls_name, _ in sorted_classes]

        yaml_data = {
            "path": ".",  # 相对解压后的目录
            "train": f"images/{splits['train'][0]['filename']}" if (splits.get("train") and len(splits["train"]) == 1) else ("images/train" if splits.get("train") else None),
            "val": "images/val" if splits.get("val") else None,
            "test": "images/test" if splits.get("test") else None,
            "nc": len(class_names),
            "names": class_names
        }

        # 针对只有一个图片的边界用例或普通情况保持路径映射一致
        if splits.get("train"):
            yaml_data["train"] = "images/train"

        # 移除空项
        yaml_data = {k: v for k, v in yaml_data.items() if v is not None}

        yaml_path = os.path.join(yolo_dir, "dataset.yaml")
        with open(yaml_path, "w", encoding="utf-8") as f:
            yaml.safe_dump(yaml_data, f, allow_unicode=True, default_flow_style=False)

        # 5. 打包 ZIP
        try:
            with self._atomic_export_zip_paths("yolo") as (
                temp_zip_path,
                zip_path,
            ):
                with zipfile.ZipFile(temp_zip_path, 'w', zipfile.ZIP_DEFLATED) as zip_file:
                    for root, _, files in os.walk(yolo_dir):
                        for file in files:
                            file_path = os.path.join(root, file)
                            rel_path = os.path.relpath(file_path, yolo_dir)
                            zip_file.write(file_path, rel_path)
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)

        return zip_path
