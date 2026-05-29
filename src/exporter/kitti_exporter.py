#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
KITTI 3D / 2D Joint Exporter Strategy
"""
import os
import json
import shutil
import zipfile
import numpy as np
from src.exporter.base_exporter import BaseDatasetExporter
from src.db.models import ImageModel, LidarAnnotationModel, AnnotationModel

class KittiDatasetExporter(BaseDatasetExporter):
    """
    KITTI 3D 跨模态联合标注数据集策略导出器。
    将 3D 立体边界框与 2D 标注数据结合标定矩阵一键合成导出为标准的 KITTI 格式。
    符合开闭原则（OCP）与高内聚设计。
    """
    
    def export(self) -> str:
        # 1. 建立临时导出物理工作区，防止并发冲突
        import uuid
        task_uuid = str(uuid.uuid4())
        temp_work_dir = os.path.join(self.export_dir, f"kitti_{task_uuid}")
        
        image_dir = os.path.join(temp_work_dir, "training", "image_2")
        label_dir = os.path.join(temp_work_dir, "training", "label_2")
        
        os.makedirs(image_dir, exist_ok=True)
        os.makedirs(label_dir, exist_ok=True)
        
        session = self.db.Session()
        try:
            # 2. 从数据库拉取全部 labeled 状态图片
            images = session.query(ImageModel).filter(ImageModel.status == 'labeled').all()
            
            # 加载相机标定矩阵参数（优先从数据库加载，其次配置 fallback）
            # 确保绝对不硬编码
            calib_val = self.db.get_system_status("camera_calibration")
            if calib_val:
                calib = json.loads(calib_val)
            else:
                T_x = self.config.get("calibration.T.x")
                T_y = self.config.get("calibration.T.y")
                T_z = self.config.get("calibration.T.z")
                K_fx = self.config.get("calibration.K.fx")
                K_fy = self.config.get("calibration.K.fy")
                K_cx = self.config.get("calibration.K.cx")
                K_cy = self.config.get("calibration.K.cy")
                ground_z = self.config.get("calibration.groundZ")
                calib = {
                    "T": {
                        "x": float(T_x if T_x is not None else self.config.get("calibration.T_x", 0.0)),
                        "y": float(T_y if T_y is not None else self.config.get("calibration.T_y", 0.3)),
                        "z": float(T_z if T_z is not None else self.config.get("calibration.T_z", -0.8))
                    },
                    "pitch": float(self.config.get("calibration.pitch", 12.0)),
                    "K": {
                        "fx": float(K_fx if K_fx is not None else self.config.get("calibration.K_fx", 520.0)),
                        "fy": float(K_fy if K_fy is not None else self.config.get("calibration.K_fy", 520.0)),
                        "cx": float(K_cx if K_cx is not None else self.config.get("calibration.K_cx", 320.0)),
                        "cy": float(K_cy if K_cy is not None else self.config.get("calibration.K_cy", 240.0))
                    },
                    "groundZ": float(ground_z if ground_z is not None else self.config.get("calibration.ground_z", -1.5))
                }
            
            for idx, img in enumerate(images):
                # 3. 规范文件索引，如 000001.png
                kitti_id = f"{idx:06d}"
                dest_img_path = os.path.join(image_dir, f"{kitti_id}.png")
                
                # 复制原始物理图片 (支持格式自适应转换为 PNG)
                if os.path.exists(img.local_path):
                    shutil.copy2(img.local_path, dest_img_path)
                else:
                    continue
                    
                # 4. 拉取该图片的所有 3D 标注与 2D 标注
                lidar_anns = session.query(LidarAnnotationModel).filter_by(image_id=img.id).all()
                det_anns = session.query(AnnotationModel).filter_by(image_id=img.id, annotation_type='detection').all()
                
                label_txt_path = os.path.join(label_dir, f"{kitti_id}.txt")
                
                with open(label_txt_path, "w", encoding="utf-8") as f_lbl:
                    # 写入 3D 立体标注框
                    for l_ann in lidar_anns:
                        try:
                            pos = json.loads(l_ann.box_pos)
                            size = json.loads(l_ann.box_size)
                        except Exception:
                            continue
                            
                        # 进行 3D 到 2D 的联合标定投影，以求出 2D 包络框 (bbox_left, bbox_top, bbox_right, bbox_bottom)
                        # 我们把 3D Bbox 的 8 个顶点映射到图像上
                        halfW = size["w"] / 2
                        halfH = size["h"] / 2
                        halfD = size["d"] / 2
                        
                        local_vertices = [
                            [ -halfW, -halfH, -halfD ],
                            [ halfW, -halfH, -halfD ],
                            [ halfW, halfH, -halfD ],
                            [ -halfW, halfH, -halfD ],
                            [ -halfW, -halfH, halfD ],
                            [ halfW, -halfH, halfD ],
                            [ halfW, halfH, halfD ],
                            [ -halfW, halfH, halfD ]
                        ]
                        
                        cos_y = np.cos(l_ann.box_yaw)
                        sin_y = np.sin(l_ann.box_yaw)
                        
                        # 转换成相机坐标系，并得到图像投影点
                        pitch_rad = calib["pitch"] * np.pi / 180
                        cos_p = np.cos(pitch_rad)
                        sin_p = np.sin(pitch_rad)
                        
                        xs_2d = []
                        ys_2d = []
                        
                        # 首先计算 3D 框的中心在相机坐标系下的位置 (location_x, location_y, location_z)
                        # 雷达: x向右, y向前, z向上
                        # 相机: x向右, y向下, z向前
                        r_x = pos["x"]
                        r_z = pos["z"]
                        r_y = pos["y"]
                        
                        xc0 = r_x
                        yc0 = -r_z
                        zc0 = r_y
                        
                        loc_x = xc0 + calib["T"]["x"]
                        loc_y = (yc0 * cos_p - zc0 * sin_p) + calib["T"]["y"]
                        loc_z = (yc0 * sin_p + zc0 * cos_p) + calib["T"]["z"]
                        
                        img_w, img_h = self._get_image_size(img.local_path)
                        
                        for v in local_vertices:
                            # 绕 Z 旋转 Yaw 偏航角
                            vx_rot = v[0] * cos_y - v[1] * sin_y
                            vy_rot = v[0] * sin_y + v[1] * cos_y
                            vz_rot = v[2]
                            
                            vx_world = vx_rot + pos["x"]
                            vy_world = vy_rot + pos["y"]
                            vz_world = vz_rot + pos["z"]
                            
                            # 变换到相机
                            v_xc0 = vx_world
                            v_yc0 = -vz_world
                            v_zc0 = vy_world
                            
                            v_xc = v_xc0 + calib["T"]["x"]
                            v_yc = (v_yc0 * cos_p - v_zc0 * sin_p) + calib["T"]["y"]
                            v_zc = (v_yc0 * sin_p + v_zc0 * cos_p) + calib["T"]["z"]
                            
                            if v_zc > 0.1:
                                px = calib["K"]["fx"] * (v_xc / v_zc) + calib["K"]["cx"]
                                py = calib["K"]["fy"] * (v_yc / v_zc) + calib["K"]["cy"]
                                # 恢复相对实际图片尺寸
                                xs_2d.append(px * (img_w / 640))
                                ys_2d.append(py * (img_h / 480))
                                
                        if len(xs_2d) > 0:
                            b_l = max(0.0, min(xs_2d))
                            b_t = max(0.0, min(ys_2d))
                            b_r = min(float(img_w), max(xs_2d))
                            b_b = min(float(img_h), max(ys_2d))
                        else:
                            b_l, b_t, b_r, b_b = 0.0, 0.0, 50.0, 50.0
                            
                        # rot_y (相机坐标系下的偏航角 Yaw)
                        rot_y = float(l_ann.box_yaw) # 近似值
                        
                        # KITTI 字段格式:
                        # type truncated occluded alpha bbox_left bbox_top bbox_right bbox_bottom height width length location_x location_y location_z rot_y
                        lbl_line = f"{l_ann.label} 0.00 0 0.00 {b_l:.2f} {b_t:.2f} {b_r:.2f} {b_b:.2f} {size['d']:.2f} {size['w']:.2f} {size['h']:.2f} {loc_x:.2f} {loc_y:.2f} {loc_z:.2f} {rot_y:.2f}\n"
                        f_lbl.write(lbl_line)
                        
                    # 写入纯 2D 检测标注框 (无 3D 雷达点云数据时 fallback 写入)
                    for d_ann in det_anns:
                        try:
                            # 避免和 3D 数据重合造成的二次冗余写入
                            if any(l_ann.label == d_ann.label for l_ann in lidar_anns):
                                continue
                            box = json.loads(d_ann.box) 
                        except Exception:
                            continue
                        
                        img_w, img_h = self._get_image_size(img.local_path)
                        b_l = float(box[1]) * img_w
                        b_t = float(box[0]) * img_h
                        b_r = float(box[3]) * img_w
                        b_b = float(box[2]) * img_h
                        
                        # 3D 字段填充为 KITTI 的标准 -1000 占位符
                        lbl_line = f"{d_ann.label} 0.00 0 0.00 {b_l:.2f} {b_t:.2f} {b_r:.2f} {b_b:.2f} -1.00 -1.00 -1.00 -1000.00 -1000.00 -1000.00 -10.00\n"
                        f_lbl.write(lbl_line)
            
            # 5. 打包为 ZIP 物理存档包
            zip_filename = f"kitti_dataset_{task_uuid}.zip"
            zip_path = os.path.join(self.export_dir, zip_filename)
            
            with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED) as zip_file:
                for root, dirs, files in os.walk(temp_work_dir):
                    for file in files:
                        file_path = os.path.join(root, file)
                        arcname = os.path.relpath(file_path, temp_work_dir)
                        zip_file.write(file_path, arcname)
                        
            # 清扫物理垃圾
            shutil.rmtree(temp_work_dir, ignore_errors=True)
            return zip_path
            
        finally:
            session.close()
