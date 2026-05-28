import os
import shutil
import tempfile
import zipfile
import json
from typing import List, Dict, Any
import cv2
from src.config.config_manager import ConfigManager
from src.db.db_manager import DBManager

class DatasetExporter:
    """
    数据集导出引擎。
    负责将数据库中已标注的目标检测、实例分割或图像分类数据集，转换为标准的 COCO 或 YOLO 格式，
    并与对应的原始图片一起打包成 ZIP 压缩包，以供用户下载。
    遵守单一职责原则与 SOLID 架构。
    """
    
    def __init__(self, config_manager: ConfigManager, db_manager: DBManager):
        self.config = config_manager
        self.db = db_manager
        self.export_dir = self.config.get("storage.export_dir", "data/exports")
        os.makedirs(self.export_dir, exist_ok=True)

    def _is_polygon_self_intersecting(self, pts: List[List[float]]) -> bool:
        """后端自相交几何检测与校验"""
        def ccw(A, B, C):
            return (C[1] - A[1]) * (B[0] - A[0]) > (B[1] - A[1]) * (C[0] - A[0])

        def intersect(A, B, C, D):
            if (A[0] == C[0] and A[1] == C[1]) or (A[0] == D[0] and A[1] == D[1]) or \
               (B[0] == C[0] and B[1] == C[1]) or (B[0] == D[0] and B[1] == D[1]):
                return False
            return ccw(A, C, D) != ccw(B, C, D) and ccw(A, B, C) != ccw(A, B, D)

        n = len(pts)
        if n < 4:
            return False

        edges = []
        for i in range(n):
            edges.append((pts[i], pts[(i + 1) % n]))

        for i in range(len(edges)):
            for j in range(i + 1, len(edges)):
                if intersect(edges[i][0], edges[i][1], edges[j][0], edges[j][1]):
                    return True
        return False

    def _get_image_size(self, image_path: str) -> tuple:
        """
        获取物理图片的实际宽高尺寸。
        若物理图片不存在或读取异常，则采用默认值 640x480。
        """
        try:
            img = cv2.imread(image_path)
            if img is not None:
                h, w = img.shape[:2]
                return w, h
        except Exception as e:
            print(f"读取图片尺寸异常: {e}")
        return 640, 480

    def export_coco(self) -> str:
        """
        导出为标准的 COCO 目标检测与实例分割格式的 ZIP 压缩包。
        包含：
          - images/ (存放标注过的图片)
          - annotations/instances_default.json (存放 COCO 标准 JSON 标注，自适应集成 segmentation 属性)
        """
        temp_dir = tempfile.mkdtemp()
        coco_dir = os.path.join(temp_dir, "coco_export")
        images_dir = os.path.join(coco_dir, "images")
        annotations_dir = os.path.join(coco_dir, "annotations")
        os.makedirs(images_dir, exist_ok=True)
        os.makedirs(annotations_dir, exist_ok=True)

        all_images = self.db.get_all_images()
        
        coco_data = {
            "images": [],
            "annotations": [],
            "categories": []
        }
        
        categories_map = {}  # label_name -> id
        cat_id_counter = 1
        ann_id_counter = 1

        for img_info in all_images:
            image_id = img_info["id"]
            local_path = img_info["local_path"]
            if not os.path.exists(local_path):
                continue

            # 查询该图片的全部标注
            anns = self.db.get_annotations_for_image(image_id)
            # 过滤出检测和实例分割标注
            valid_anns = [a for a in anns if a["annotation_type"] in ["detection", "segmentation"]]
            if not valid_anns:
                continue

            # 获取图片尺寸
            w, h = self._get_image_size(local_path)
            
            # 复制原图到临时导出目录
            shutil.copy(local_path, os.path.join(images_dir, img_info["filename"]))

            coco_data["images"].append({
                "id": image_id,
                "file_name": img_info["filename"],
                "width": w,
                "height": h
            })

            for ann in valid_anns:
                label = ann["label"]
                if label not in categories_map:
                    categories_map[label] = cat_id_counter
                    coco_data["categories"].append({
                        "id": cat_id_counter,
                        "name": label,
                        "supercategory": "none"
                    })
                    cat_id_counter += 1
                
                cat_id = categories_map[label]
                
                # 1. 归一化 box 坐标还原为 COCO 绝对像素坐标 [x_min, y_min, width, height]
                abs_xmin, abs_ymin, abs_width, abs_height = 0.0, 0.0, 0.0, 0.0
                if ann.get("box"):
                    ymin, xmin, ymax, xmax = ann["box"]
                    # 防御性截断，将坐标强制约束在 [0.0, 1.0] 区间，防止产生非法负坐标
                    ymin_c = max(0.0, min(1.0, ymin))
                    xmin_c = max(0.0, min(1.0, xmin))
                    ymax_c = max(0.0, min(1.0, ymax))
                    xmax_c = max(0.0, min(1.0, xmax))
                    
                    abs_xmin = xmin_c * w
                    abs_ymin = ymin_c * h
                    abs_width = (xmax_c - xmin_c) * w
                    abs_height = (ymax_c - ymin_c) * h
                elif ann.get("polygon") and len(ann["polygon"]) > 0:
                    # 如果只有多边形坐标，通过多边形顶点反向推导 Bounding Box 范围
                    xs = [pt[0] * w for pt in ann["polygon"]]
                    ys = [pt[1] * h for pt in ann["polygon"]]
                    abs_xmin = min(xs)
                    abs_ymin = min(ys)
                    abs_width = max(xs) - abs_xmin
                    abs_height = max(ys) - abs_ymin

                # 2. 对实例分割 (segmentation) 部分转换绝对坐标格式 [[x1, y1, x2, y2, ...]]
                segmentation_list = []
                if ann.get("polygon") and len(ann["polygon"]) >= 3 and not self._is_polygon_self_intersecting(ann["polygon"]):
                    flat_poly = []
                    for pt in ann["polygon"]:
                        flat_poly.append(round(pt[0] * w, 2))
                        flat_poly.append(round(pt[1] * h, 2))
                    segmentation_list = [flat_poly]
                else:
                    # 自适应降级兼容：如果是常规框，转换成四角多边形写入 segmentation 字段中
                    flat_poly = [
                        round(abs_xmin, 2), round(abs_ymin, 2),
                        round(abs_xmin + abs_width, 2), round(abs_ymin, 2),
                        round(abs_xmin + abs_width, 2), round(abs_ymin + abs_height, 2),
                        round(abs_xmin, 2), round(abs_ymin + abs_height, 2)
                    ]
                    segmentation_list = [flat_poly]

                coco_data["annotations"].append({
                    "id": ann_id_counter,
                    "image_id": image_id,
                    "category_id": cat_id,
                    "bbox": [round(abs_xmin, 2), round(abs_ymin, 2), round(abs_width, 2), round(abs_height, 2)],
                    "segmentation": segmentation_list,
                    "area": round(abs_width * abs_height, 2),
                    "iscrowd": 0
                })
                ann_id_counter += 1

        # 写入 COCO JSON 文件
        with open(os.path.join(annotations_dir, "instances_default.json"), "w", encoding="utf-8") as f:
            json.dump(coco_data, f, indent=4, ensure_ascii=False)

        try:
            # 压包为 zip
            zip_path = os.path.join(self.export_dir, "coco_dataset_export.zip")
            with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED) as zip_file:
                for root, _, files in os.walk(coco_dir):
                    for file in files:
                        file_path = os.path.join(root, file)
                        rel_path = os.path.relpath(file_path, coco_dir)
                        zip_file.write(file_path, rel_path)
        finally:
            # 擦除临时工作空间，容错删除防闪退，规避文件占用锁定崩溃
            shutil.rmtree(temp_dir, ignore_errors=True)
            
        return zip_path

    def export_yolo(self) -> str:
        """
        导出为标准的 YOLO 格式的 ZIP 压缩包。
        对于包含多边形的实例分割标注，自动写入 [class_idx x1 y1 x2 y2 ...] 归一化点集格式；
        对于检测框标注，优雅兼容写入检测框格式。
        """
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
            # 压包为 zip
            zip_path = os.path.join(self.export_dir, "yolo_dataset_export.zip")
            with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED) as zip_file:
                for root, _, files in os.walk(yolo_dir):
                    for file in files:
                        file_path = os.path.join(root, file)
                        rel_path = os.path.relpath(file_path, yolo_dir)
                        zip_file.write(file_path, rel_path)
        finally:
            # 擦除临时目录，容错删除防闪退，规避文件占用锁定崩溃
            shutil.rmtree(temp_dir, ignore_errors=True)
            
        return zip_path

