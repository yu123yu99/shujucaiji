import os
import shutil
import tempfile
import zipfile
import json
from src.exporter.base_exporter import BaseDatasetExporter

class CocoDatasetExporter(BaseDatasetExporter):
    """
    COCO 格式数据集导出插件。
    将目标检测与实例分割标注转换为标准的 COCO JSON 结构。
    """
    
    def export(self) -> str:
        temp_dir = tempfile.mkdtemp()
        coco_dir = os.path.join(temp_dir, "coco_export")
        images_dir = os.path.join(coco_dir, "images")
        annotations_dir = os.path.join(coco_dir, "annotations")
        os.makedirs(images_dir, exist_ok=True)
        os.makedirs(annotations_dir, exist_ok=True)

        categories_map = {}  # label_name -> id
        cat_id_counter = 1
        ann_id_counter = 1

        # 临时写入文件以避免全量数据驻留内存
        tmp_img_path = os.path.join(temp_dir, "images.tmp")
        tmp_ann_path = os.path.join(temp_dir, "annotations.tmp")

        # 动态读取分批查询尺寸，防止硬编码
        chunk_size = int(self.config.get("database.export_chunk_size", 1000))

        first_image = True
        first_ann = True

        with open(tmp_img_path, "w", encoding="utf-8") as tmp_img_file, \
             open(tmp_ann_path, "w", encoding="utf-8") as tmp_ann_file:

            last_id = 0
            while True:
                chunk = self.db.get_images_page(last_id, chunk_size)
                if not chunk:
                    break

                for img_info in chunk:
                    image_id = img_info["id"]
                    local_path = img_info["local_path"]
                    if not os.path.exists(local_path):
                        continue

                    # 查询该图片的全部标注
                    anns = self.db.get_annotations_for_image(image_id)
                    valid_anns = [a for a in anns if a["annotation_type"] in ["detection", "segmentation"]]
                    if not valid_anns:
                        continue

                    # 获取图片尺寸
                    w, h = self._get_image_size(local_path)
                    
                    # 复制原图到临时导出目录
                    shutil.copy(local_path, os.path.join(images_dir, img_info["filename"]))

                    # 写入图片 JSON 片段
                    image_obj = {
                        "id": image_id,
                        "file_name": img_info["filename"],
                        "width": w,
                        "height": h
                    }
                    if not first_image:
                        tmp_img_file.write(",\n")
                    tmp_img_file.write(json.dumps(image_obj, ensure_ascii=False))
                    first_image = False

                    for ann in valid_anns:
                        label = ann["label"]
                        if label not in categories_map:
                            categories_map[label] = cat_id_counter
                            cat_id_counter += 1
                        
                        cat_id = categories_map[label]
                        
                        # 1. 归一化坐标还原为绝对像素坐标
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

                        # 2. 分割格式转换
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

                        ann_obj = {
                            "id": ann_id_counter,
                            "image_id": image_id,
                            "category_id": cat_id,
                            "bbox": [round(abs_xmin, 2), round(abs_ymin, 2), round(abs_width, 2), round(abs_height, 2)],
                            "segmentation": segmentation_list,
                            "area": round(abs_width * abs_height, 2),
                            "iscrowd": 0
                        }
                        if not first_ann:
                            tmp_ann_file.write(",\n")
                        tmp_ann_file.write(json.dumps(ann_obj, ensure_ascii=False))
                        first_ann = False
                        ann_id_counter += 1

                last_id = chunk[-1]["id"]
                if len(chunk) < chunk_size:
                    break

        # 3. 将临时文件内容以流式 Buffer 合并拼接写入最终 COCO JSON 文件
        final_json_path = os.path.join(annotations_dir, "instances_default.json")
        with open(final_json_path, "w", encoding="utf-8") as f:
            f.write('{\n"images": [\n')
            
            # 流式拷贝图片片断
            if os.path.exists(tmp_img_path):
                with open(tmp_img_path, "r", encoding="utf-8") as temp_in:
                    while True:
                        buf = temp_in.read(65536)  # 64KB chunk
                        if not buf:
                            break
                        f.write(buf)
            
            f.write('\n],\n"annotations": [\n')
            
            # 流式拷贝标注片断
            if os.path.exists(tmp_ann_path):
                with open(tmp_ann_path, "r", encoding="utf-8") as temp_in:
                    while True:
                        buf = temp_in.read(65536)
                        if not buf:
                            break
                        f.write(buf)
            
            f.write('\n],\n"categories": [\n')
            
            # 写入类别元信息
            categories_list = []
            for name, cid in categories_map.items():
                categories_list.append({
                    "id": cid,
                    "name": name,
                    "supercategory": "none"
                })
            
            categories_json = json.dumps(categories_list, indent=4, ensure_ascii=False)
            # 为了符合缩进美化，稍微调整写入
            f.write(categories_json)
            f.write('\n}\n')

        # 4. 打包 ZIP
        try:
            zip_path = os.path.join(self.export_dir, "coco_dataset_export.zip")
            with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED) as zip_file:
                for root, _, files in os.walk(coco_dir):
                    for file in files:
                        file_path = os.path.join(root, file)
                        rel_path = os.path.relpath(file_path, coco_dir)
                        zip_file.write(file_path, rel_path)
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)
            
        return zip_path

