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
from concurrent.futures import ThreadPoolExecutor, as_completed
from src.exporter.base_exporter import BaseDatasetExporter
from src.db.models import ImageModel, LidarAnnotationModel, AnnotationModel

def _export_single_frame(task: dict) -> bool:
    """
    工作线程导出单帧 KITTI 数据。
    所有参数均为纯 Python 对象，零数据库连接，保障多线程安全和最高速度。
    """
    kitti_id = task["kitti_id"]
    local_path = task["local_path"]
    image_dir = task["image_dir"]
    label_dir = task["label_dir"]
    calib_dir = task["calib_dir"]
    calib = task["calib"]
    lidar_anns = task["lidar_anns"]
    det_anns = task["det_anns"]

    dest_img_path = os.path.join(image_dir, f"{kitti_id}.png")

    # 1. 复制物理图片
    if os.path.exists(local_path):
        try:
            shutil.copy2(local_path, dest_img_path)
        except Exception as e:
            print(f"[KITTI Export Error] Failed to copy image {local_path} to {dest_img_path}: {e}")
            return False
    else:
        return False

    # 2. 读取图片宽高，为 3D-2D 变换与标定提供真实底座，避免多线程重入瓶颈
    img_w, img_h = 640, 480
    import cv2
    try:
        img_temp = cv2.imread(local_path)
        if img_temp is not None:
            img_h, img_w = img_temp.shape[:2]
    except Exception as e:
        print(f"[KITTI Export Warning] Read image size failed for {local_path}: {e}")

    # 3. 准备写入 label_2 的 txt 文件
    label_txt_path = os.path.join(label_dir, f"{kitti_id}.txt")

    with open(label_txt_path, "w", encoding="utf-8") as f_lbl:
        # 3.1 写入 3D 立体标注框 (NumPy 矢量化高性能计算)
        for l_ann in lidar_anns:
            try:
                pos = l_ann["box_pos"]
                if isinstance(pos, str):
                    pos = json.loads(pos)
                size = l_ann["box_size"]
                if isinstance(size, str):
                    size = json.loads(size)
            except Exception:
                continue

            # 使用 NumPy 矢量化进行 8 顶点坐标系的高速变换
            halfW = size["w"] / 2
            halfH = size["h"] / 2
            halfD = size["d"] / 2

            local_vertices = np.array([
                [ -halfW, -halfH, -halfD ],
                [ halfW, -halfH, -halfD ],
                [ halfW, halfH, -halfD ],
                [ -halfW, halfH, -halfD ],
                [ -halfW, -halfH, halfD ],
                [ halfW, -halfH, halfD ],
                [ halfW, halfH, halfD ],
                [ -halfW, halfH, halfD ]
            ], dtype=np.float32)

            cos_y = np.cos(l_ann["box_yaw"])
            sin_y = np.sin(l_ann["box_yaw"])

            # 绕 Z 轴偏航旋转矩阵
            R_yaw = np.array([
                [cos_y, -sin_y, 0],
                [sin_y, cos_y, 0],
                [0, 0, 1]
            ], dtype=np.float32)

            vertices_rot = local_vertices @ R_yaw.T
            pos_arr = np.array([pos["x"], pos["y"], pos["z"]], dtype=np.float32)
            vertices_world = vertices_rot + pos_arr

            # 变换到相机坐标系第一阶段位置 (雷达 x,y,z -> 相机 x, -z, y)
            xc0 = vertices_world[:, 0]
            yc0 = -vertices_world[:, 2]
            zc0 = vertices_world[:, 1]

            # 变换到相机坐标系第二阶段位置 (俯仰角 Pitch 变换)
            pitch_rad = calib["pitch"] * np.pi / 180
            cos_p = np.cos(pitch_rad)
            sin_p = np.sin(pitch_rad)

            v_xc = xc0 + calib["T"]["x"]
            v_yc = (yc0 * cos_p - zc0 * sin_p) + calib["T"]["y"]
            v_zc = (yc0 * sin_p + zc0 * cos_p) + calib["T"]["z"]

            # 计算 3D 框的中心在相机坐标系下的位置
            r_x = pos["x"]
            r_z = pos["z"]
            r_y = pos["y"]
            xc0_c = r_x
            yc0_c = -r_z
            zc0_c = r_y

            loc_x = xc0_c + calib["T"]["x"]
            loc_y = (yc0_c * cos_p - zc0_c * sin_p) + calib["T"]["y"]
            loc_z = (yc0_c * sin_p + zc0_c * cos_p) + calib["T"]["z"]

            # 矢量化掩码过滤，滤除视场后方的无效投影点
            valid_mask = v_zc > 0.1
            if np.any(valid_mask):
                v_xc_v = v_xc[valid_mask]
                v_yc_v = v_yc[valid_mask]
                v_zc_v = v_zc[valid_mask]

                px = (calib["K"]["fx"] * (v_xc_v / v_zc_v) + calib["K"]["cx"]) * (img_w / 640)
                py = (calib["K"]["fy"] * (v_yc_v / v_zc_v) + calib["K"]["cy"]) * (img_h / 480)

                b_l = max(0.0, float(np.min(px)))
                b_t = max(0.0, float(np.min(py)))
                b_r = min(float(img_w), float(np.max(px)))
                b_b = min(float(img_h), float(np.max(py)))
            else:
                b_l, b_t, b_r, b_b = 0.0, 0.0, 50.0, 50.0

            rot_y = float(l_ann["box_yaw"])
            lbl_line = f"{l_ann['label']} 0.00 0 0.00 {b_l:.2f} {b_t:.2f} {b_r:.2f} {b_b:.2f} {size['d']:.2f} {size['w']:.2f} {size['h']:.2f} {loc_x:.2f} {loc_y:.2f} {loc_z:.2f} {rot_y:.2f}\n"
            f_lbl.write(lbl_line)

        # 3.2 写入纯 2D 检测标注框作为 fallback (无雷达 3D 标注时写入)
        for d_ann in det_anns:
            try:
                # 避免和 3D 数据重合造成的二次冗余写入
                if any(l_ann["label"] == d_ann["label"] for l_ann in lidar_anns):
                    continue
                box = d_ann["box"]
                if isinstance(box, str):
                    box = json.loads(box)
            except Exception:
                continue

            b_l = float(box[1]) * img_w
            b_t = float(box[0]) * img_h
            b_r = float(box[3]) * img_w
            b_b = float(box[2]) * img_h

            lbl_line = f"{d_ann['label']} 0.00 0 0.00 {b_l:.2f} {b_t:.2f} {b_r:.2f} {b_b:.2f} -1.00 -1.00 -1.00 -1000.00 -1000.00 -1000.00 -10.00\n"
            f_lbl.write(lbl_line)

    # 4. 写入标定参数到 calib 物理文件
    calib_txt_path = os.path.join(calib_dir, f"{kitti_id}.txt")

    fx_s = calib["K"]["fx"] * (img_w / 640)
    fy_s = calib["K"]["fy"] * (img_h / 480)
    cx_s = calib["K"]["cx"] * (img_w / 640)
    cy_s = calib["K"]["cy"] * (img_h / 480)

    pitch_rad = calib["pitch"] * np.pi / 180
    cos_p = np.cos(pitch_rad)
    sin_p = np.sin(pitch_rad)

    r11, r12, r13, tx = 1.0, 0.0, 0.0, calib["T"]["x"]
    r21, r22, r23, ty = 0.0, -sin_p, -cos_p, calib["T"]["y"]
    r31, r32, r33, tz = 0.0, cos_p, -sin_p, calib["T"]["z"]

    p2_line = f"P2: {fx_s:.6e} 0.000000e+00 {cx_s:.6e} 0.000000e+00 0.000000e+00 {fy_s:.6e} {cy_s:.6e} 0.000000e+00 0.000000e+00 0.000000e+00 1.000000e+00 0.000000e+00"
    p0_line = p2_line.replace("P2:", "P0:")
    p1_line = p2_line.replace("P2:", "P1:")
    p3_line = p2_line.replace("P2:", "P3:")

    r0_line = "R0_rect: 1.000000e+00 0.000000e+00 0.000000e+00 0.000000e+00 1.000000e+00 0.000000e+00 0.000000e+00 0.000000e+00 1.000000e+00"
    tr_line = f"Tr_velo_to_cam: {r11:.6e} {r12:.6e} {r13:.6e} {tx:.6e} {r21:.6e} {r22:.6e} {r23:.6e} {ty:.6e} {r31:.6e} {r32:.6e} {r33:.6e} {tz:.6e}"
    imu_line = "Tr_imu_to_velo: 9.999976e-01 7.553071e-04 -2.035826e-03 -8.086759e-01 -7.854027e-04 9.998898e-01 -1.482298e-02 3.195559e-01 2.024406e-03 1.482454e-02 9.998881e-01 -7.997231e-02"

    with open(calib_txt_path, "w", encoding="utf-8") as f_cal:
        f_cal.write(p0_line + "\n")
        f_cal.write(p1_line + "\n")
        f_cal.write(p2_line + "\n")
        f_cal.write(p3_line + "\n")
        f_cal.write(r0_line + "\n")
        f_cal.write(tr_line + "\n")
        f_cal.write(imu_line + "\n")

    return True

class KittiDatasetExporter(BaseDatasetExporter):
    """
    KITTI 3D 跨模态联合标注数据集策略导出器。
    将 3D 立体边界框与 2D 标注数据结合标定矩阵一键合成导出为标准的 KITTI 格式。
    进行了 NumPy 矢量化矩阵投影与多线程并发安全重构。
    符合开闭原则 (OCP) 与 SOLID 高并发设计。
    """
    def export(self) -> str:
        # 1. 建立临时导出物理工作区，防止并发冲突
        import uuid
        task_uuid = str(uuid.uuid4())
        temp_work_dir = os.path.join(self.export_dir, f"kitti_{task_uuid}")

        image_dir = os.path.join(temp_work_dir, "training", "image_2")
        label_dir = os.path.join(temp_work_dir, "training", "label_2")
        calib_dir = os.path.join(temp_work_dir, "training", "calib")

        os.makedirs(image_dir, exist_ok=True)
        os.makedirs(label_dir, exist_ok=True)
        os.makedirs(calib_dir, exist_ok=True)

        session = self.db.Session()
        try:
            # 2. 一次性从数据库中批量查询全部 labeled 图像，消除 N+1 物理查询，极大提升数据库层性能
            images = session.query(ImageModel).filter(ImageModel.status == 'labeled').all()
            image_ids = [img.id for img in images]

            if not image_ids:
                print("[KITTI Export] Warning: No labeled images found to export.")
                # 即使为空也建立基础的 zip 压缩包，维持一致的行为接口
                zip_filename = f"kitti_dataset_{task_uuid}.zip"
                zip_path = os.path.join(self.export_dir, zip_filename)
                with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED) as zip_file:
                    pass
                shutil.rmtree(temp_work_dir, ignore_errors=True)
                return zip_path

            # 3. 批量查询 Lidar 标注与 2D 检测标注，用 Python Map 在内存中极速关联
            lidar_anns = session.query(LidarAnnotationModel).filter(LidarAnnotationModel.image_id.in_(image_ids)).all()
            det_anns = session.query(AnnotationModel).filter(
                AnnotationModel.image_id.in_(image_ids),
                AnnotationModel.annotation_type == 'detection'
            ).all()

            lidar_anns_map = {}
            for la in lidar_anns:
                lidar_anns_map.setdefault(la.image_id, []).append(la)

            det_anns_map = {}
            for da in det_anns:
                det_anns_map.setdefault(da.image_id, []).append(da)

            # 4. 加载相机联合内外参标定参数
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

            # 5. 完全在主线程中进行数据解包与内存化序列（Memory Serialization），
            # 彻底杜绝子线程多并发下隐式触发 SQL lazy load，确保 100% 线程安全！
            task_list = []
            for idx, img in enumerate(images):
                kitti_id = f"{idx:06d}"

                # 5.1 优先自适应读取并反序列化当前图片的帧级专属标定参数，无特定配置时退避降级到全局 calib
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
                    except Exception as ex:
                        print(f"[KITTI Export Warning] Failed to parse custom frame calibration for image {img.id}: {ex}")

                lidar_list = []
                for la in lidar_anns_map.get(img.id, []):
                    lidar_list.append({
                        "label": la.label,
                        "box_pos": la.box_pos,
                        "box_size": la.box_size,
                        "box_yaw": la.box_yaw
                    })

                det_list = []
                for da in det_anns_map.get(img.id, []):
                    det_list.append({
                        "label": da.label,
                        "box": da.box
                    })

                task_list.append({
                    "kitti_id": kitti_id,
                    "local_path": img.local_path,
                    "image_dir": image_dir,
                    "label_dir": label_dir,
                    "calib_dir": calib_dir,
                    "calib": frame_calib,
                    "lidar_anns": lidar_list,
                    "det_anns": det_list
                })

            # 6. 从全局配置文件读取高并发线程数上限，杜绝任何硬编码，优雅实施多线程并行加速
            export_workers = int(self.config.get("storage.export_workers", 4))
            print(f"[KITTI Export] Starting multi-threaded batch export. Frames: {len(task_list)}, Workers: {export_workers}")

            success_count = 0
            with ThreadPoolExecutor(max_workers=export_workers) as executor:
                futures = {executor.submit(_export_single_frame, task): task for task in task_list}
                for future in as_completed(futures):
                    try:
                        if future.result():
                            success_count += 1
                    except Exception as e:
                        print(f"[KITTI Export Error] Failed to export single frame: {e}")

            print(f"[KITTI Export] Successfully exported {success_count}/{len(task_list)} frames.")

            # 7. 打包为 ZIP 物理存档包
            zip_filename = f"kitti_dataset_{task_uuid}.zip"
            zip_path = os.path.join(self.export_dir, zip_filename)

            with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED) as zip_file:
                for root, dirs, files in os.walk(temp_work_dir):
                    for file in files:
                        file_path = os.path.join(root, file)
                        arcname = os.path.relpath(file_path, temp_work_dir)
                        zip_file.write(file_path, arcname)

            # 8. 清扫物理工作区
            shutil.rmtree(temp_work_dir, ignore_errors=True)
            return zip_path

        finally:
            session.close()
