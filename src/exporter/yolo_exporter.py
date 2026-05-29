import os
import shutil
import tempfile
import zipfile
from src.exporter.base_exporter import BaseDatasetExporter

class YoloDatasetExporter(BaseDatasetExporter):
    """
    YOLO 格式数据集导出插件。
    支持目标检测与实例分割两种子格式导出。
    """
    
    def export(self) -> str:
        temp_dir = tempfile.mkdtemp()
        yolo_dir = os.path.join(temp_dir, "yolo_export")
        images_dir = os.path.join(yolo_dir, "images")
        labels_dir = os.path.join(yolo_dir, "labels")
        os.makedirs(images_dir, exist_ok=True)
        os.makedirs(labels_dir, exist_ok=True)

        all_images = self.db.get_all_images()
        
        categories_map = {}  # label_name -> index (从 0 开始)
        cat_id_counter = 0

        # 1. 建立类别统一序号索引
        for img_info in all_images:
            image_id = img_info["id"]
            anns = self.db.get_annotations_for_image(image_id)
            valid_anns = [a for a in anns if a["annotation_type"] in ["detection", "segmentation"]]
            for ann in valid_anns:
                label = ann["label"]
                if label not in categories_map:
                    categories_map[label] = cat_id_counter
                    cat_id_counter += 1

        # 2. 生成标签文件并拷贝图片
        for img_info in all_images:
            image_id = img_info["id"]
            local_path = img_info["local_path"]
            if not os.path.exists(local_path):
                continue

            anns = self.db.get_annotations_for_image(image_id)
            valid_anns = [a for a in anns if a["annotation_type"] in ["detection", "segmentation"]]
            if not valid_anns:
                continue

            # 拷贝图片
            shutil.copy(local_path, os.path.join(images_dir, img_info["filename"]))

            # YOLO 标注 txt 路径
            base_name = os.path.splitext(img_info["filename"])[0]
            txt_path = os.path.join(labels_dir, f"{base_name}.txt")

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

        # 3. 写入 classes.txt
        sorted_classes = sorted(categories_map.items(), key=lambda x: x[1])
        with open(os.path.join(yolo_dir, "classes.txt"), "w", encoding="utf-8") as f:
            for cls_name, _ in sorted_classes:
                f.write(f"{cls_name}\n")

        try:
            zip_path = os.path.join(self.export_dir, "yolo_dataset_export.zip")
            with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED) as zip_file:
                for root, _, files in os.walk(yolo_dir):
                    for file in files:
                        file_path = os.path.join(root, file)
                        rel_path = os.path.relpath(file_path, yolo_dir)
                        zip_file.write(file_path, rel_path)
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)
            
        return zip_path
