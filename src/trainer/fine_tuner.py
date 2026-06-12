import os
import time
import random
from typing import Dict, Any, List, Callable, Optional
from src.config.config_manager import ConfigManager

try:
    import torch
    import torch.nn as nn
    import torch.optim as optim
    from torch.utils.data import DataLoader, Dataset
    from torchvision import transforms
    from PIL import Image
except ImportError:
    torch = None
    nn = None
    optim = None
    DataLoader = None
    Dataset = None
    transforms = None
    Image = None

class LabelingDataset(Dataset):
    """
    通用标注数据集读取器。
    接收标注记录列表进行训练。
    数据记录格式: [{"image_path": "...", "label": 0}]
    """
    def __init__(self, data_list: List[Dict[str, Any]], transform=None):
        self.data_list = data_list
        self.transform = transform

    def __len__(self):
        return len(self.data_list)

    def __getitem__(self, idx):
        item = self.data_list[idx]
        image_path = item["image_path"]
        label = item["label"]

        # 加载图像
        image = Image.open(image_path).convert("RGB")
        if self.transform:
            image = self.transform(image)

        return image, torch.tensor(label, dtype=torch.long)


class ClassificationFineTuner:
    """
    模型微调训练器。
    用于根据标注好的分类数据对 PyTorch 模型进行微调。
    所有的超参数（Epochs, Batch Size, LR, 优化器等）全部动态配置，严禁硬编码。
    """
    def __init__(self, config_manager: ConfigManager, model: Any = None, device: Optional[str] = None):
        """
        Args:
            config_manager (ConfigManager): 全局配置管理器。
            model (Any): 要进行微调的 PyTorch 模型实例。
            device (str): 可选，指定微调使用的硬件设备，例如 "cuda:0"。
        """
        self.config = config_manager
        self.model = model

        if torch is None:
            raise ImportError("PyTorch is not installed. FineTuner cannot run.")

        # 1. 硬件配置读取，所有参数从全局配置文件中读取，严禁硬编码
        fallback_device = self.config.get("training.default_device", "cpu")
        if device is not None:
            device_config = device
        else:
            device_config = fallback_device

        if "cuda" in device_config and torch.cuda.is_available():
            self.device = torch.device(device_config)
        else:
            self.device = torch.device(fallback_device)

        # 2. 超参数读取
        self.epochs = int(self.config.get("training.default_epochs", 10))
        self.batch_size = int(self.config.get("training.default_batch_size", 8))
        self.lr = float(self.config.get("training.default_learning_rate", 0.001))
        self.optimizer_type = self.config.get("training.default_optimizer", "adam").lower()
        self.random_seed = int(self.config.get("training.random_seed", 42))

        self.model_save_dir = self.config.get("storage.model_dir", "data/models")
        self.disk_expansion_prevention = bool(self.config.get("training.disk_expansion_prevention", True))
        os.makedirs(self.model_save_dir, exist_ok=True)

        # 3. 参数化数据归一化与裁剪尺寸
        self.img_size = int(self.config.get("training.classification_img_size", 224))
        self.norm_mean = self.config.get("training.normalization_mean", [0.485, 0.456, 0.406])
        self.norm_std = self.config.get("training.normalization_std", [0.229, 0.224, 0.225])

        # 4. 数据预处理与增强设定
        self.train_transform = transforms.Compose([
            transforms.RandomResizedCrop(self.img_size),
            transforms.RandomHorizontalFlip(),
            transforms.ToTensor(),
            transforms.Normalize(mean=self.norm_mean, std=self.norm_std)
        ])

    def setup_model_for_finetuning(self, num_classes: int) -> None:
        """
        修改模型的最后一层分类器，并依据全局配置启用 PEFT/LoRA 高效微调机制。
        """
        if self.model is None:
            raise ValueError("No model provided for fine-tuning.")

        # 调用 Model Head Remapper 策略模式，解耦模型骨架修改，彻底满足 OCP 与 SRP 原则
        from src.trainer.head_remapper import HeadRemapperFactory
        remapper = HeadRemapperFactory.get_remapper(self.model)
        self.model = remapper.remap(self.model, num_classes)

        # 判断并拉取 PEFT/LoRA 配置，完全避免硬编码
        self.peft_enabled = bool(self.config.get("training.peft.enabled", True))
        if self.peft_enabled:
            try:
                from peft import LoraConfig, get_peft_model
                peft_config = LoraConfig(
                    r=int(self.config.get("training.peft.lora_r", 8)),
                    lora_alpha=int(self.config.get("training.peft.lora_alpha", 16)),
                    target_modules=self.config.get("training.peft.target_modules", None),
                    lora_dropout=float(self.config.get("training.peft.lora_dropout", 0.05)),
                    bias=self.config.get("training.peft.lora_bias", "none"),
                    modules_to_save=self.config.get("training.peft.modules_to_save", ["fc", "classifier"])
                )
                self.model = get_peft_model(self.model, peft_config)
                print("[PEFT/LoRA] Successfully wrapped model with LoRA Config!")
            except ImportError:
                print("[PEFT/LoRA] peft library not installed. Falling back to head-only parameter freezing (Head-Tuning)...")
                # 经典高效 Adapter 退化：仅解冻分类头参数，其余主干全部冻结
                for name, param in self.model.named_parameters():
                    if any(head_key in name for head_key in ["fc", "classifier", "last"]):
                        param.requires_grad = True
                    else:
                        param.requires_grad = False

        self.model.to(self.device)

    def train(self, all_data: List[Dict[str, Any]], validation_data: List[Dict[str, Any]] = None, on_epoch_end: Optional[Callable] = None) -> str:
        """
        启动微调训练。

        Args:
            all_data (List[Dict]): 全部的标注数据集。若 validation_data 未提供，将对其进行 8:2 自动切分。
            validation_data (List[Dict]): 可选验证数据集。
            on_epoch_end (Callable): Epoch 结束的回调函数，用于实时状态推送。

        Returns:
            str: 训练完成后保存权重的路径。
        """
        if not all_data:
            raise ValueError("Train dataset is empty.")

        # 小样本前置拦截防御，防止由于数据量过少导致微调不收敛或严重过拟合
        min_samples = int(self.config.get("training.min_fine_tune_samples", 10))

        # 坏样本与损坏图前置过滤防御，防止运行时 PIL 损坏图读取导致训练中断
        valid_data = []
        for item in all_data:
            img_path = item.get("image_path")
            if not img_path or not os.path.exists(img_path):
                print(f"[Warning] Image file not found, skipping: {img_path}")
                continue
            try:
                # 尝试用 PIL 打开并校验图像完整性
                with Image.open(img_path) as img:
                    img.verify()
                valid_data.append(item)
            except Exception as img_err:
                print(f"[Warning] Image verification failed for {img_path}: {img_err}. Skipping this sample.")

        if len(valid_data) < min_samples:
            raise ValueError(f"Fine-tuning failed: Valid labeled sample size after filtering ({len(valid_data)}) is less than the required minimum threshold ({min_samples}). Please verify image data integrity.")

        all_data = valid_data

        # 1. 自动划分为训练集和验证集 (8:2)
        if not validation_data:
            data_copy = list(all_data)
            # 固定随机种子确保切分结果和训练对比的一致性与可复现性
            random.seed(self.random_seed)
            random.shuffle(data_copy)

            # 当样本数极少时，不划分验证集，以全部样本进行训练 (防范小样本崩溃)
            if len(data_copy) < 5:
                train_data = data_copy
                val_data = data_copy
            else:
                split_idx = int(len(data_copy) * 0.8)
                train_data = data_copy[:split_idx]
                val_data = data_copy[split_idx:]
        else:
            train_data = all_data
            val_data = validation_data

        # 2. 实例化 Dataset 与 DataLoader
        train_dataset = LabelingDataset(train_data, transform=self.train_transform)
        # 如果 Batch Size 大于数据集长度，自适应调小（防止 DataLoader 报错）
        current_batch_size = min(self.batch_size, len(train_dataset))
        train_loader = DataLoader(train_dataset, batch_size=current_batch_size, shuffle=True, drop_last=False)

        # 验证集 Dataset (为了保证评估时不产生数据增强噪点，单独用一个 eval 变换，只缩放和归一化)
        val_transform = transforms.Compose([
            transforms.Resize((self.img_size, self.img_size)),
            transforms.ToTensor(),
            transforms.Normalize(mean=self.norm_mean, std=self.norm_std)
        ])
        val_dataset = LabelingDataset(val_data, transform=val_transform)
        val_batch_size = min(self.batch_size, len(val_dataset))
        val_loader = DataLoader(val_dataset, batch_size=val_batch_size, shuffle=False, drop_last=False)

        # 3. 定义损失函数与优化器
        criterion = nn.CrossEntropyLoss()

        if self.optimizer_type == "adam":
            optimizer = optim.Adam(self.model.parameters(), lr=self.lr)
        elif self.optimizer_type == "sgd":
            sgd_mom = float(self.config.get("training.sgd_momentum", 0.9))
            sgd_wd = float(self.config.get("training.sgd_weight_decay", 1e-4))
            optimizer = optim.SGD(self.model.parameters(), lr=self.lr, momentum=sgd_mom, weight_decay=sgd_wd)
        else:
            optimizer = optim.Adam(self.model.parameters(), lr=self.lr)

        print(f"Starting model fine-tuning on {self.device}...")
        print(f"Train samples: {len(train_data)}, Validation samples: {len(val_data)}")

        # 为了可复现，设置 PyTorch 随机种子
        torch.manual_seed(self.random_seed)
        if torch.cuda.is_available():
            torch.cuda.manual_seed_all(self.random_seed)

        best_val_acc = -1.0
        best_path = os.path.join(self.model_save_dir, "finetuned_model_best.pth")
        last_path = os.path.join(self.model_save_dir, "finetuned_model_last.pth")

        for epoch in range(self.epochs):
            # --- 训练循环 ---
            self.model.train()
            running_loss = 0.0
            correct = 0
            total = 0

            for inputs, labels in train_loader:
                inputs, labels = inputs.to(self.device), labels.to(self.device)

                optimizer.zero_grad()
                outputs = self.model(inputs)
                loss = criterion(outputs, labels)
                loss.backward()

                # 注入自适应梯度裁剪，防御 NaN 崩塌与梯度爆炸
                clip_max_norm = float(self.config.get("training.clip_grad_max_norm", 10.0))
                torch.nn.utils.clip_grad_norm_(self.model.parameters(), max_norm=clip_max_norm)
                optimizer.step()

                running_loss += loss.item() * inputs.size(0)
                _, predicted = outputs.max(1)
                total += labels.size(0)
                correct += predicted.eq(labels).sum().item()

            epoch_loss = running_loss / len(train_dataset)
            epoch_acc = 100.0 * correct / total

            # --- 验证循环 (Validation Step) ---
            self.model.eval()
            val_running_loss = 0.0
            val_correct = 0
            val_total = 0

            with torch.no_grad():
                for val_inputs, val_labels in val_loader:
                    val_inputs, val_labels = val_inputs.to(self.device), val_labels.to(self.device)
                    val_outputs = self.model(val_inputs)
                    v_loss = criterion(val_outputs, val_labels)

                    val_running_loss += v_loss.item() * val_inputs.size(0)
                    _, val_predicted = val_outputs.max(1)
                    val_total += val_labels.size(0)
                    val_correct += val_predicted.eq(val_labels).sum().item()

            val_loss = val_running_loss / len(val_dataset)
            val_acc = 100.0 * val_correct / val_total

            print(f"Epoch {epoch+1}/{self.epochs} - Loss: {epoch_loss:.4f} - Acc: {epoch_acc:.2f}% | Val Loss: {val_loss:.4f} - Val Acc: {val_acc:.2f}%")

            # 4. 回调更新状态
            if on_epoch_end:
                on_epoch_end(
                    epoch + 1,
                    self.epochs,
                    float(epoch_loss),
                    float(epoch_acc),
                    float(val_loss),
                    float(val_acc)
                )

            # 磁盘零膨胀防护：在 Epoch 中保存最佳和最终模型
            if self.disk_expansion_prevention:
                torch.save(self.model.state_dict(), last_path)
                if val_acc > best_val_acc:
                    best_val_acc = val_acc
                    torch.save(self.model.state_dict(), best_path)
                    print(f"Epoch {epoch+1}: New best validation accuracy {val_acc:.2f}%! Saved best model.")

        # 5. 保存与导出最终权重
        if self.disk_expansion_prevention:
            print(f"Fine-tuning complete. Best validation accuracy: {best_val_acc:.2f}%")
            # 分别触发 best 和 last 模型的 ONNX 转换
            if os.path.exists(best_path):
                try:
                    self.export_to_onnx(best_path)
                except Exception as export_err:
                    print(f"Warning: Best model ONNX export failed: {export_err}")
            if os.path.exists(last_path):
                try:
                    self.export_to_onnx(last_path)
                except Exception as export_err:
                    print(f"Warning: Last model ONNX export failed: {export_err}")
            return best_path
        else:
            timestamp = int(time.time())
            save_filename = f"finetuned_model_{timestamp}.pth"
            save_path = os.path.join(self.model_save_dir, save_filename)

            torch.save(self.model.state_dict(), save_path)
            print(f"Fine-tuning complete. Model weights saved to: {save_path}")

            try:
                self.export_to_onnx(save_path)
            except Exception as export_err:
                print(f"Warning: Automatic ONNX export failed: {export_err}")

            self._cleanup_old_models(prefix="finetuned_model")

            return save_path

    def export_to_onnx(self, pth_path: str) -> str:
        """
        将训练保存的 PyTorch .pth 权重文件转换为 ONNX 格式，
        并依据配置执行 INT8 动态量化。
        """
        if torch is None:
            return ""

        try:
            # 1. 载入权重并置于评估模式
            self.model.eval()

            onnx_path = pth_path.replace(".pth", ".onnx")

            # 2. 准备 dummy input (分类通常是 3 通道图片)
            dummy_input = torch.randn(1, 3, self.img_size, self.img_size, device=self.device)

            # 3. 执行导出
            opset_ver = int(self.config.get("training.onnx_opset_version", 12))
            torch.onnx.export(
                self.model,
                dummy_input,
                onnx_path,
                export_params=True,
                opset_version=opset_ver,
                do_constant_folding=True,
                input_names=['input'],
                output_names=['output'],
                dynamic_axes={'input': {0: 'batch_size'}, 'output': {0: 'batch_size'}}
            )
            print(f"ONNX model exported to: {onnx_path}")

            # 4. 判断并执行动态量化 (INT8)
            quantize = self.config.get("training.onnx_quantization", True)
            if quantize:
                try:
                    from onnxruntime.quantization import quantize_dynamic, QuantType
                    quant_path = onnx_path.replace(".onnx", "_quant.onnx")
                    weight_type_str = self.config.get("quantization.weight_type", "QUInt8")
                    if weight_type_str == "QInt8":
                        w_type = QuantType.QInt8
                    else:
                        w_type = QuantType.QUInt8

                    quantize_dynamic(
                        onnx_path,
                        quant_path,
                        weight_type=w_type
                    )
                    print(f"Quantized ONNX model saved to: {quant_path}")
                    # 删除未量化的原始 ONNX 文件，保持目录整洁
                    if os.path.exists(onnx_path):
                        os.remove(onnx_path)
                    return quant_path
                except Exception as q_err:
                    print(f"Warning: ONNX quantization failed, keeping original ONNX: {q_err}")
                    return onnx_path

            return onnx_path
        except Exception as e:
            print(f"Error exporting PyTorch model to ONNX: {e}")
            return ""

    def tune_from_db(self, db: Any, req: Any, on_epoch_end: Optional[Callable] = None) -> str:
        """
        [SOLID重构] 从数据库拉取标注数据并驱动微调训练流程的顶层内聚业务方法。
        使得 routes.py 完全解耦，符合单一职责原则。
        """
        labeled_data = db.get_labeled_dataset("classification")
        if not labeled_data:
            raise ValueError("Fine-tuning failed: No labeled classification dataset found in database.")

        train_list = []
        for item in labeled_data:
            lbl_name = item["label"]
            if lbl_name in req.label_map:
                train_list.append({
                    "image_path": item["local_path"],
                    "label": req.label_map[lbl_name]
                })

        if not train_list:
            raise ValueError("Fine-tuning failed: No dataset records matched the provided label map.")

        # 调整分类器输出层
        num_classes = len(req.label_map)
        self.setup_model_for_finetuning(num_classes)

        # 启动训练
        return self.train(train_list, on_epoch_end=on_epoch_end)

    def _cleanup_old_models(self, prefix: str, keep: Optional[int] = None) -> None:
        """
        保持 storage.model_dir 下特定前缀的微调模型文件数目不超过 keep 个，自动清理旧模型。
        """
        if keep is None:
            keep = int(self.config.get("training.keep_models", 3))
        import glob
        try:
            pattern = os.path.join(self.model_save_dir, f"{prefix}_*")
            # 清理 .pth 和 .onnx 权重
            for ext in [".pth", ".onnx"]:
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
