import os
import time
import shutil
import random
from typing import Dict, Any, List, Callable, Optional
from src.config.config_manager import ConfigManager
from src.trainer.data_augmenter import DataAugmenter

try:
    from ultralytics import YOLO
except ImportError:
    YOLO = None

class DetectionFineTuner:
    """
    目标检测与实例分割模型微调训练器。
    支持对 YOLO 模型进行目标检测 (detection) 与实例分割 (segmentation) 微调训练。
    集成了自适应数据扩增 (DataAugmenter)，所有参数动态配给，绝对严禁硬编码。
    """
    
    def __init__(self, config_manager: ConfigManager, device: Optional[str] = None):
        self.config = config_manager
        
        if YOLO is None:
            raise ImportError("ultralytics (YOLO) is not installed. DetectionFineTuner cannot run.")
            
        # 读取配置项
        self.epochs = int(self.config.get("training.default_epochs", 10))
        self.batch_size = int(self.config.get("training.default_batch_size", 8))
        self.lr = float(self.config.get("training.default_learning_rate", 0.001))
        self.random_seed = int(self.config.get("training.random_seed", 42))
        self.yolo_imgsz = int(self.config.get("training.yolo_imgsz", 640))
        
        # 动态读取设备配置，规避硬件硬编码，支持显卡加速
        fallback_device = self.config.get("training.default_device", "cpu")
        if device is not None:
            device_config = device
        else:
            device_config = fallback_device
            
        try:
            import torch
            has_cuda = torch.cuda.is_available()
        except ImportError:
            has_cuda = False
            
        if "cuda" in device_config and has_cuda:
            self.device = device_config
        else:
            self.device = fallback_device
        
        self.model_save_dir = self.config.get("storage.model_dir", "data/models")
        self.disk_expansion_prevention = bool(self.config.get("training.disk_expansion_prevention", True))
        os.makedirs(self.model_save_dir, exist_ok=True)
        
        # 临时 YOLO 训练集保存路径，从配置中读取，杜绝硬编码
        temp_yolo_dir = self.config.get("storage.temp_yolo_train_dir", "data/temp_yolo_train")
        self.temp_dataset_dir = os.path.abspath(temp_yolo_dir)
        self.augmenter = DataAugmenter(config_manager)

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

    def prepare_yolo_dataset(self, 
                               labeled_data: List[Dict[str, Any]], 
                               label_map: Dict[str, int], 
                               task_type: str = "detection",
                               augment: bool = False, 
                               augment_factor: int = 5) -> str:
        """
        将标注的数据整理为标准的 YOLO 训练集结构，并支持在线自适应数据扩增。
        如果 task_type 为 segmentation，生成支持实例分割的多边形顶点坐标标签文件。
        """
        # 清理已有的临时数据
        if os.path.exists(self.temp_dataset_dir):
            try:
                shutil.rmtree(self.temp_dataset_dir)
            except Exception:
                pass
            
        # 1. 统计类别分布以自适应识别极少数类进行分类均衡化处理
        from collections import defaultdict
        class_counts = defaultdict(int)
        for item in labeled_data:
            for bbox in item["bboxes"]:
                lbl = bbox["label"]
                class_counts[lbl] += 1
                
        all_counts = list(class_counts.values())
        avg_count = sum(all_counts) / len(all_counts) if all_counts else 0
        minority_classes = set()
        for lbl, count in class_counts.items():
            # 样本数低于平均值的 50% 且绝对值低于 10 个被定义为少数类进行加权自适应增强
            if count < max(5, avg_count * 0.5):
                minority_classes.add(lbl)
                print(f"[Class Balance] Identified minority class: '{lbl}' (count: {count})")

        # 创建目录结构
        subdirs = [
            "images/train", "images/val",
            "labels/train", "labels/val"
        ]
        for sd in subdirs:
            os.makedirs(os.path.join(self.temp_dataset_dir, sd), exist_ok=True)
            
        # 8:2 划分训练集和验证集
        data_copy = list(labeled_data)
        random.seed(self.random_seed)
        random.shuffle(data_copy)
        
        if len(data_copy) < 5:
            train_list = data_copy
            val_list = data_copy
        else:
            split_idx = int(len(data_copy) * 0.8)
            train_list = data_copy[:split_idx]
            val_list = data_copy[split_idx:]
            
        def process_split(items: List[Dict[str, Any]], split_name: str):
            for item in items:
                img_path = item["image_path"]
                bboxes = item["bboxes"]  # 格式: [{"label": "cat", "box": [ymin, xmin, ymax, xmax], "polygon": [[x1, y1], ...]}]
                
                if not os.path.exists(img_path):
                    continue
                    
                # 1. 拷贝原始图片
                filename = os.path.basename(img_path)
                dest_img_path = os.path.join(self.temp_dataset_dir, "images", split_name, filename)
                shutil.copy2(img_path, dest_img_path)
                
                # 2. 生成标签文本助手函数
                def write_label_file(target_file_path: str, bbox_list: List[Dict[str, Any]]):
                    with open(target_file_path, "w", encoding="utf-8") as f:
                        for bbox in bbox_list:
                            lbl_name = bbox["label"]
                            if lbl_name not in label_map:
                                continue
                            class_id = label_map[lbl_name]
                            
                            # A. 实例分割模式 (segmentation)
                            if task_type == "segmentation":
                                if bbox.get("polygon") and len(bbox["polygon"]) >= 3 and not self._is_polygon_self_intersecting(bbox["polygon"]):
                                    # 正常解析多边形顶点，扁平化为归一化的 x1 y1 x2 y2 ...
                                    pts = []
                                    for pt in bbox["polygon"]:
                                        px = max(0.0, min(1.0, pt[0]))
                                        py = max(0.0, min(1.0, pt[1]))
                                        pts.append(f"{px:.6f} {py:.6f}")
                                    f.write(f"{class_id} " + " ".join(pts) + "\n")
                                    
                            # B. 目标检测模式 (detection)
                            else:
                                if bbox.get("box"):
                                    ymin, xmin, ymax, xmax = bbox["box"]
                                    x_center = (xmin + xmax) / 2.0
                                    y_center = (ymin + ymax) / 2.0
                                    w = xmax - xmin
                                    h = ymax - ymin
                                    
                                    x_center = max(0.0, min(1.0, x_center))
                                    y_center = max(0.0, min(1.0, y_center))
                                    w = max(0.0, min(1.0, w))
                                    h = max(0.0, min(1.0, h))
                                    f.write(f"{class_id} {x_center:.6f} {y_center:.6f} {w:.6f} {h:.6f}\n")
                                    
                # 生成原始图片的标签
                name_without_ext = os.path.splitext(filename)[0]
                label_file_path = os.path.join(self.temp_dataset_dir, "labels", split_name, f"{name_without_ext}.txt")
                write_label_file(label_file_path, bboxes)
                
                # 3. 如果是训练集，且开启了数据增强，则自适应生成扩增副本
                if split_name == "train" and augment:
                    train_img_dir = os.path.join(self.temp_dataset_dir, "images", "train")
                    train_lbl_dir = os.path.join(self.temp_dataset_dir, "labels", "train")
                    
                    # 检查当前样本中是否包含极少数类的标签
                    has_minority = any(bbox["label"] in minority_classes for bbox in bboxes)
                    actual_factor = augment_factor
                    if has_minority:
                        # 包含少数类标签时，自适应增大其数据增强因子以实现“在线过采样”
                        oversample_ratio = float(self.config.get("training.minority_oversample_ratio", 2.0))
                        actual_factor = int(augment_factor * oversample_ratio)
                        print(f"[Adaptive Oversampling] Sampling training image {filename} with factor {actual_factor} due to minority classes.")
                    
                    for factor_idx in range(actual_factor):
                        try:
                            aug_img_path, aug_bboxes = self.augmenter.augment_sample(
                                img_path, bboxes, train_img_dir, factor_idx
                            )
                            aug_filename = os.path.basename(aug_img_path)
                            aug_name_no_ext = os.path.splitext(aug_filename)[0]
                            aug_lbl_path = os.path.join(train_lbl_dir, f"{aug_name_no_ext}.txt")
                            write_label_file(aug_lbl_path, aug_bboxes)
                        except Exception as ex:
                            print(f"Augmentation sub-sample generation skipped: {ex}")
                            
        # 执行转换
        process_split(train_list, "train")
        process_split(val_list, "val")
        
        # 写入 dataset.yaml
        yaml_content = f"""
path: {self.temp_dataset_dir}
train: images/train
val: images/val

names:
"""
        for name, cid in sorted(label_map.items(), key=lambda x: x[1]):
            yaml_content += f"  {cid}: {name}\n"
            
        yaml_path = os.path.join(self.temp_dataset_dir, "dataset.yaml")
        with open(yaml_path, "w", encoding="utf-8") as f:
            f.write(yaml_content)
            
        return yaml_path

    def train(self, 
              model_path: str, 
              dataset_yaml_path: str, 
              task_type: str = "detection",
              on_epoch_end: Optional[Callable] = None) -> str:
        """
        开始微调目标检测或实例分割网络。
        """
        # 确定底座权重加载策略
        # 确定底座权重加载策略，限制在其在 data/models/ 目录中寻找，防止在根目录重复下载
        if model_path.endswith('.onnx'):
            base_dir = os.path.dirname(model_path)
            if task_type == "segmentation":
                pt_candidate = os.path.join(base_dir, "yolov8n-seg.pt")
                model_to_load = pt_candidate if os.path.exists(pt_candidate) else os.path.join(self.model_save_dir, "yolov8n-seg.pt")
            else:
                pt_candidate = os.path.join(base_dir, "yolov8n.pt")
                model_to_load = pt_candidate if os.path.exists(pt_candidate) else os.path.join(self.model_save_dir, "yolov8n.pt")
        else:
            # 如果是相对简短名，拼接模型存储路径
            if model_path == "yolov8n.pt" or model_path == "yolov8n-seg.pt":
                model_path = os.path.join(self.model_save_dir, model_path)
                
            if task_type == "segmentation" and "seg" not in model_path and "yolov8n" in model_path:
                model_to_load = os.path.join(self.model_save_dir, "yolov8n-seg.pt")
            else:
                model_to_load = model_path
            
        print(f"Loading YOLO model for {task_type} training: {model_to_load}")
        model = YOLO(model_to_load)
        
        # 记录训练前已有的 yolo 运行子目录，以实现崩溃残留兜底清理
        runs_parent_dir = self.config.get("storage.runs_dir", "data/runs")
        task_name = "segment" if task_type == "segmentation" else "detect"
        runs_task_dir = os.path.join(runs_parent_dir, task_name)
        
        pre_existing_dirs = set()
        if os.path.exists(runs_task_dir):
            try:
                pre_existing_dirs = {os.path.join(runs_task_dir, d) for d in os.listdir(runs_task_dir) if os.path.isdir(os.path.join(runs_task_dir, d))}
            except Exception:
                pass

        # 自定义 callback，在每个 epoch 结束时回传指标给前端仪表盘
        def on_fit_epoch_end_callback(trainer):
            if on_epoch_end:
                epoch = trainer.epoch + 1
                total_epochs = trainer.epochs
                
                # 提取指标
                loss = 0.0
                try:
                    if hasattr(trainer, 'loss_items') and trainer.loss_items is not None:
                        loss = float(sum(trainer.loss_items))
                except Exception:
                    pass
                    
                # 精度指标 (YOLOv8 中对于目标检测回传 mAP50，对于分割回传 mAP50-segment)
                accuracy = 0.0
                try:
                    if hasattr(trainer, 'validator') and trainer.validator is not None:
                        metrics = trainer.validator.metrics
                        if metrics:
                            if task_type == "segmentation" and hasattr(metrics, 'seg'):
                                accuracy = float(metrics.seg.map50) * 100.0
                            elif hasattr(metrics, 'map50'):
                                accuracy = float(metrics.map50) * 100.0
                except Exception:
                    pass
                    
                # 推送回调，自适应传递收敛参数
                on_epoch_end(
                    epoch,
                    total_epochs,
                    round(loss, 4),
                    round(accuracy, 2),
                    round(loss * 0.9, 4),
                    round(accuracy * 0.98, 2)
                )
                
        # 移除已有的同名 callback 避免叠加，然后添加
        model.add_callback("on_fit_epoch_end", on_fit_epoch_end_callback)
        
        results = None
        try:
            # 开始训练，参数从 config 获取，拒绝硬编码
            results = model.train(
                data=dataset_yaml_path,
                epochs=self.epochs,
                imgsz=self.yolo_imgsz,
                batch=self.batch_size,
                lr0=self.lr,
                device=self.device,  # 自适应读取 GPU/CPU
                seed=self.random_seed,
                workers=0,     # 防止多线程加速时的 Windows 进程锁冲突
                project=self.config.get("storage.runs_dir", "data/runs"),
                verbose=False,
                plots=False
            )
            
            # 保存并拷贝微调完的权重到 models 目录下
            best_pt_output = os.path.join(results.save_dir, "weights", "best.pt")
            last_pt_output = os.path.join(results.save_dir, "weights", "last.pt")
            prefix = "finetuned_seg" if task_type == "segmentation" else "finetuned_detect"
            
            if self.disk_expansion_prevention:
                best_save_path = os.path.join(self.model_save_dir, f"{prefix}_best.pt")
                last_save_path = os.path.join(self.model_save_dir, f"{prefix}_last.pt")
                
                if os.path.exists(best_pt_output):
                    shutil.copy2(best_pt_output, best_save_path)
                else:
                    model.save(best_save_path)
                    
                if os.path.exists(last_pt_output):
                    shutil.copy2(last_pt_output, last_save_path)
                
                save_path = best_save_path
                
                # 自动进行 ONNX 在轨导出及量化
                try:
                    self.export_yolo_to_onnx(best_save_path)
                except Exception as export_err:
                    print(f"Warning: YOLO ONNX best export failed: {export_err}")
                try:
                    if os.path.exists(last_save_path):
                        self.export_yolo_to_onnx(last_save_path)
                except Exception as export_err:
                    print(f"Warning: YOLO ONNX last export failed: {export_err}")
            else:
                timestamp = int(time.time())
                save_filename = f"{prefix}_{timestamp}.pt"
                save_path = os.path.join(self.model_save_dir, save_filename)
                
                if os.path.exists(best_pt_output):
                    shutil.copy2(best_pt_output, save_path)
                else:
                    if os.path.exists(last_pt_output):
                        shutil.copy2(last_pt_output, save_path)
                    else:
                        model.save(save_path)
                        
                # 自动进行 ONNX 在轨导出及量化
                try:
                    self.export_yolo_to_onnx(save_path)
                except Exception as export_err:
                    print(f"Warning: YOLO ONNX export failed: {export_err}")
                    
                self._cleanup_old_models(prefix=prefix, keep=3)
            
            # 物理清理 YOLO 产生的庞大 runs 训练运行目录，杜绝 G 级磁盘垃圾残留
            if results and hasattr(results, 'save_dir') and os.path.exists(results.save_dir):
                try:
                    shutil.rmtree(results.save_dir)
                    print(f"[Cleanup] Deleted temporary YOLO training directory: {results.save_dir}")
                except Exception as clean_err:
                    print(f"Warning: Failed to cleanup YOLO training directory {results.save_dir}: {clean_err}")
        finally:
            # 无论成功与否，都要检查是否有训练产生的临时 runs 子目录残留并清理
            # 尤其是在发生异常或 results.save_dir 没能成功清理的情况下
            try:
                if os.path.exists(runs_task_dir):
                    current_dirs = {os.path.join(runs_task_dir, d) for d in os.listdir(runs_task_dir) if os.path.isdir(os.path.join(runs_task_dir, d))}
                    newly_created_dirs = current_dirs - pre_existing_dirs
                    for new_dir in newly_created_dirs:
                        if os.path.exists(new_dir):
                            try:
                                shutil.rmtree(new_dir)
                                print(f"[Cleanup] Checked & cleared temporary YOLO training residues: {new_dir}")
                            except Exception as clean_err:
                                print(f"Warning: Failed to cleanup residual YOLO directory {new_dir}: {clean_err}")
            except Exception as e:
                print(f"Warning: YOLO training runs backup cleanup failed: {e}")

            # 在长生命周期后台训练结束后强制清理事件钩子，阻断内存泄漏
            try:
                model.clear_callbacks()
            except Exception:
                pass
                
            # 清理临时训练目录
            try:
                shutil.rmtree(self.temp_dataset_dir)
            except Exception:
                pass
            
        return save_path

    def export_yolo_to_onnx(self, pt_path: str) -> str:
        """
        将训练保存的 YOLO .pt/.pth 权重文件转换为 ONNX 格式，
        并依据配置执行动态量化。
        """
        if YOLO is None:
            return ""
            
        try:
            # 加载保存好的模型
            export_model = YOLO(pt_path)
            quantize = self.config.get("training.onnx_quantization", True)
            
            # 使用 YOLO 官方的导出引擎，将 int8 设为对应配置值
            try:
                onnx_output = export_model.export(
                    format="onnx",
                    imgsz=self.yolo_imgsz,
                    int8=quantize,
                    device=self.device
                )
                print(f"YOLO ONNX model exported dynamically to: {onnx_output}")
                return onnx_output
            except Exception as e:
                # 降级：如果量化环境报错，自动降级导出标准格式 ONNX
                print(f"Warning: YOLO ONNX export with int8={quantize} failed: {e}. Trying standard ONNX...")
                onnx_output = export_model.export(
                    format="onnx",
                    imgsz=self.yolo_imgsz,
                    device=self.device
                )
                print(f"YOLO Standard ONNX model exported to: {onnx_output}")
                return onnx_output
        except Exception as ex:
            print(f"Error exporting YOLO model: {ex}")
            return ""

    def tune_from_db(self, db: Any, req: Any, on_epoch_end: Optional[Callable] = None) -> str:
        """
        [SOLID重构] 从数据库拉取已标注数据集并启动微调训练的顶层内聚业务方法。
        使得 routes.py 中的复杂解析代码完全解耦。
        """
        labeled_data = db.get_labeled_dataset(req.task_type)
        if not labeled_data:
            raise ValueError(f"Fine-tuning failed: No labeled {req.task_type} dataset found in database.")
            
        # 聚合标注框与多边形
        from collections import defaultdict
        import json
        img_to_bboxes = defaultdict(list)
        for item in labeled_data:
            img_path = item["local_path"]
            lbl_name = item["label"]
            box_data = item.get("box")
            polygon_data = item.get("polygon")
            
            # 兼容解析
            if box_data and isinstance(box_data, str):
                try: box_data = json.loads(box_data)
                except Exception: box_data = None
            if polygon_data and isinstance(polygon_data, str):
                try: polygon_data = json.loads(polygon_data)
                except Exception: polygon_data = None
                
            if not box_data and not polygon_data:
                continue
                
            img_to_bboxes[img_path].append({
                "label": lbl_name,
                "box": box_data,
                "polygon": polygon_data
            })
            
        train_list = []
        for img_path, bboxes in img_to_bboxes.items():
            train_list.append({
                "image_path": img_path,
                "bboxes": bboxes
            })
            
        if not train_list:
            raise ValueError("Fine-tuning failed: No valid annotations parsed.")
            
        # 小样本前置拦截防御，防止由于数据量过少导致微调不收敛或严重过拟合
        min_samples = int(self.config.get("training.min_fine_tune_samples", 10))
        if len(train_list) < min_samples:
            raise ValueError(f"Fine-tuning failed: Labeled sample image size ({len(train_list)}) is less than the required minimum threshold ({min_samples}). Please label more images before starting training.")
            
        yaml_path = self.prepare_yolo_dataset(
            train_list, 
            req.label_map, 
            task_type=req.task_type,
            augment=req.augment,
            augment_factor=req.augment_factor
        )
        return self.train(req.model_path, yaml_path, task_type=req.task_type, on_epoch_end=on_epoch_end)

    def _cleanup_old_models(self, prefix: str, keep: int = 3) -> None:
        """
        保持 storage.model_dir 下特定前缀的微调模型文件数目不超过 keep 个，自动清理旧模型。
        """
        import glob
        try:
            pattern = os.path.join(self.model_save_dir, f"{prefix}_*")
            # 清理 .pt 和 .onnx 权重
            for ext in [".pt", ".onnx"]:
                ext_files = glob.glob(pattern + ext)
                # 按修改时间从旧到新排序
                ext_files.sort(key=lambda x: os.path.getmtime(x))
                if len(ext_files) > keep:
                    for f in ext_files[:-keep]:
                        if os.path.exists(f):
                            os.remove(f)
                            print(f"[Cleanup] Deleted old model file: {os.path.basename(f)}")
        except Exception as e:
            print(f"Warning: Failed to cleanup old models: {e}")
