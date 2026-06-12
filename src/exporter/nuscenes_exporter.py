#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
nuScenes 3D / 2D Joint Exporter Strategy
"""
import os
import json
import shutil
import zipfile
from src.exporter.base_exporter import BaseDatasetExporter
from src.db.models import ImageModel, LidarAnnotationModel, AnnotationModel

class NuscenesDatasetExporter(BaseDatasetExporter):
    """
    nuScenes 3D/2D 跨模态联合标注数据集策略导出器。
    以标准的 nuScenes 通用 JSON schema 规范导出 3D 立体框与 2D 检测数据。
    符合开闭原则（OCP）与 SOLID 架构。
    """

    def export(self) -> str:
        # 1. 建立临时物理工作区
        import uuid
        task_uuid = str(uuid.uuid4())
        temp_work_dir = os.path.join(self.export_dir, f"nuscenes_{task_uuid}")

        samples_dir = os.path.join(temp_work_dir, "samples")
        os.makedirs(samples_dir, exist_ok=True)

        session = self.db.Session()
        try:
            # 2. 拉取所有 labeled 状态的图片
            images = session.query(ImageModel).filter(ImageModel.status == 'labeled').all()

            annotations_data = []
            calibration_data = {}

            # 读取相机外参及内参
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

            calibration_data = {}

            for idx, img in enumerate(images):
                nusc_id = f"sample_{idx:05d}"
                dest_file_name = f"{nusc_id}.png"
                dest_img_path = os.path.join(samples_dir, dest_file_name)

                # 复制图片
                if os.path.exists(img.local_path):
                    shutil.copy2(img.local_path, dest_img_path)
                else:
                    continue

                # 3.1 优先自适应解析并使用帧级专属标定参数，无特定参数时降级退避至全局 calib
                frame_calib = calib
                if img.calibration_params:
                    try:
                        params = img.calibration_params
                        if isinstance(params, str):
                            params = json.loads(params)
                        if isinstance(params, dict) and "K" in params and "T" in params and "pitch" in params and "groundZ" in params:
                            frame_calib = {
                                "T": {
                                    "x": float(params["T"].get("x", 0.0)),
                                    "y": float(params["T"].get("y", 0.3)),
                                    "z": float(params["T"].get("z", -0.8))
                                },
                                "pitch": float(params.get("pitch", 12.0)),
                                "K": {
                                    "fx": float(params["K"].get("fx", 520.0)),
                                    "fy": float(params["K"].get("fy", 520.0)),
                                    "cx": float(params["K"].get("cx", 320.0)),
                                    "cy": float(params["K"].get("cy", 240.0))
                                },
                                "groundZ": float(params.get("groundZ", -1.5))
                            }
                    except Exception:
                        pass

                # 写入该 sample 专属的传感器标定字典以防全局硬耦合
                calibration_data[nusc_id] = {
                    "sensor_calibration": {
                        "translation": [frame_calib["T"]["x"], frame_calib["T"]["y"], frame_calib["T"]["z"]],
                        "rotation_pitch": frame_calib["pitch"],
                        "camera_intrinsic": [
                            [frame_calib["K"]["fx"], 0.0, frame_calib["K"]["cx"]],
                            [0.0, frame_calib["K"]["fy"], frame_calib["K"]["cy"]],
                            [0.0, 0.0, 1.0]
                        ]
                    }
                }

                # 在循环开头只读取一次尺寸，防止IO读取开销过高
                img_w, img_h = self._get_image_size(img.local_path)

                # 3. 提取 3D 与 2D 标注
                lidar_anns = session.query(LidarAnnotationModel).filter_by(image_id=img.id).all()
                det_anns = session.query(AnnotationModel).filter_by(image_id=img.id, annotation_type='detection').all()

                sample_record = {
                    "sample_token": nusc_id,
                    "file_name": dest_file_name,
                    "width": img_w,
                    "height": img_h,
                    "lidar_boxes": [],
                    "camera_boxes_2d": []
                }

                # 写入 3D 立体框 (标准 nuScenes schema)
                for l_ann in lidar_anns:
                    try:
                        pos = json.loads(l_ann.box_pos)
                        size = json.loads(l_ann.box_size)
                    except Exception:
                        continue

                    sample_record["lidar_boxes"].append({
                        "label": l_ann.label,
                        "translation": [pos["x"], pos["y"], pos["z"]],
                        "size": [size["w"], size["l"] if "l" in size else size["d"], size["h"]],
                        "yaw": float(l_ann.box_yaw),
                        "velocity": [0.0, 0.0, 0.0],
                        "num_lidar_pts": 100
                    })

                # 写入 2D 检测框
                for d_ann in det_anns:
                    try:
                        if any(l_ann.label == d_ann.label for l_ann in lidar_anns):
                            continue
                        box = json.loads(d_ann.box)
                    except Exception:
                        continue

                    sample_record["camera_boxes_2d"].append({
                        "label": d_ann.label,
                        "bbox": [
                            float(box[1]) * img_w,  # left
                            float(box[0]) * img_h,  # top
                            float(box[3]) * img_w,  # right
                            float(box[2]) * img_h   # bottom
                        ],
                        "confidence": float(d_ann.confidence if hasattr(d_ann, 'confidence') else 1.0)
                    })

                annotations_data.append(sample_record)

            # 4. 写入 JSON 元数据文件
            with open(os.path.join(temp_work_dir, "annotations.json"), "w", encoding="utf-8") as f_ann:
                json.dump(annotations_data, f_ann, indent=2, ensure_ascii=False)

            with open(os.path.join(temp_work_dir, "calibration.json"), "w", encoding="utf-8") as f_cal:
                json.dump(calibration_data, f_cal, indent=2, ensure_ascii=False)

            # 5. 一键物理打包为 ZIP
            zip_filename = f"nuscenes_dataset_{task_uuid}.zip"
            zip_path = os.path.join(self.export_dir, zip_filename)

            with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED) as zip_file:
                for root, dirs, files in os.walk(temp_work_dir):
                    for file in files:
                        file_path = os.path.join(root, file)
                        arcname = os.path.relpath(file_path, temp_work_dir)
                        zip_file.write(file_path, arcname)

            # 清理临时物理目录
            shutil.rmtree(temp_work_dir, ignore_errors=True)
            return zip_path

        finally:
            session.close()
