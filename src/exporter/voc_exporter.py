import os
import shutil
import zipfile
import xml.etree.ElementTree as ET
from src.exporter.base_exporter import BaseDatasetExporter

class VocDatasetExporter(BaseDatasetExporter):
    """
    Pascal VOC XML 格式数据集导出插件。
    对应每张图片生成一个 Pascal VOC 标准 XML 文件。
    """
    
    def export(self) -> str:
        temp_dir = self._make_temp_export_dir("voc")
        voc_dir = os.path.join(temp_dir, "voc_export")
        images_dir = os.path.join(voc_dir, "images")
        annotations_dir = os.path.join(voc_dir, "annotations")
        os.makedirs(images_dir, exist_ok=True)
        os.makedirs(annotations_dir, exist_ok=True)

        all_images = self.db.get_all_images()

        for img_info in all_images:
            image_id = img_info["id"]
            local_path = img_info["local_path"]
            if not os.path.exists(local_path):
                continue

            anns = self.db.get_annotations_for_image(image_id)
            valid_anns = [a for a in anns if a["annotation_type"] in ["detection", "segmentation"]]
            if not valid_anns:
                continue

            # 拷贝物理图片
            shutil.copy(local_path, os.path.join(images_dir, img_info["filename"]))

            w, h = self._get_image_size(local_path)

            # 构造 XML 树
            annotation = ET.Element("annotation")
            
            folder = ET.SubElement(annotation, "folder")
            folder.text = "images"
            
            filename = ET.SubElement(annotation, "filename")
            filename.text = img_info["filename"]
            
            path_node = ET.SubElement(annotation, "path")
            path_node.text = local_path
            
            source = ET.SubElement(annotation, "source")
            database = ET.SubElement(source, "database")
            database.text = "shujucaiji"
            
            size = ET.SubElement(annotation, "size")
            width_node = ET.SubElement(size, "width")
            width_node.text = str(w)
            height_node = ET.SubElement(size, "height")
            height_node.text = str(h)
            depth_node = ET.SubElement(size, "depth")
            depth_node.text = "3"
            
            segmented = ET.SubElement(annotation, "segmented")
            segmented.text = "0"

            for ann in valid_anns:
                obj = ET.SubElement(annotation, "object")
                name = ET.SubElement(obj, "name")
                name.text = ann["label"]
                
                pose = ET.SubElement(obj, "pose")
                pose.text = "Unspecified"
                
                truncated = ET.SubElement(obj, "truncated")
                truncated.text = "0"
                
                difficult = ET.SubElement(obj, "difficult")
                difficult.text = "0"
                
                bndbox = ET.SubElement(obj, "bndbox")
                
                # 坐标解析与物理还原
                abs_xmin, abs_ymin, abs_xmax, abs_ymax = 0.0, 0.0, 0.0, 0.0
                if ann.get("box"):
                    ymin, xmin, ymax, xmax = ann["box"]
                    abs_xmin = max(0.0, min(1.0, xmin)) * w
                    abs_ymin = max(0.0, min(1.0, ymin)) * h
                    abs_xmax = max(0.0, min(1.0, xmax)) * w
                    abs_ymax = max(0.0, min(1.0, ymax)) * h
                elif ann.get("polygon") and len(ann["polygon"]) > 0:
                    xs = [pt[0] * w for pt in ann["polygon"]]
                    ys = [pt[1] * h for pt in ann["polygon"]]
                    abs_xmin = min(xs)
                    abs_ymin = min(ys)
                    abs_xmax = max(xs)
                    abs_ymax = max(ys)
                    
                xmin_node = ET.SubElement(bndbox, "xmin")
                xmin_node.text = str(int(round(abs_xmin)))
                ymin_node = ET.SubElement(bndbox, "ymin")
                ymin_node.text = str(int(round(abs_ymin)))
                xmax_node = ET.SubElement(bndbox, "xmax")
                xmax_node.text = str(int(round(abs_xmax)))
                ymax_node = ET.SubElement(bndbox, "ymax")
                ymax_node.text = str(int(round(abs_ymax)))

            # 保存 XML 文件
            xml_filename = os.path.splitext(img_info["filename"])[0] + ".xml"
            xml_path = os.path.join(annotations_dir, xml_filename)
            tree = ET.ElementTree(annotation)
            
            # 使用 ET.indent 美化输出
            try:
                ET.indent(tree, space="    ")
            except Exception:
                pass
            tree.write(xml_path, encoding="utf-8", xml_declaration=True)

        try:
            with self._atomic_export_zip_paths("voc") as (
                temp_zip_path,
                zip_path,
            ):
                with zipfile.ZipFile(temp_zip_path, 'w', zipfile.ZIP_DEFLATED) as zip_file:
                    for root, _, files in os.walk(voc_dir):
                        for file in files:
                            file_path = os.path.join(root, file)
                            rel_path = os.path.relpath(file_path, voc_dir)
                            zip_file.write(file_path, rel_path)
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)
            
        return zip_path
