import os
import shutil
import sys

def main():
    try:
        from ultralytics import YOLO
    except ImportError:
        print("[ERROR] 无法导入 ultralytics 库。请确保 pip install ultralytics 成功完成。")
        sys.exit(1)

    try:
        sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
        from src.config.config_manager import ConfigManager
        config = ConfigManager("config.yaml")
        model_dir = config.get("storage.model_dir", "data/models")
        model_name = config.get("models.local.yolo.model_name", "yolov8n.pt")
        onnx_model_name = config.get("models.local.yolo.onnx_model_name", "yolov8n.onnx")
        yolo_imgsz = int(config.get("training.yolo_imgsz", 640))
        onnx_opset = int(config.get("training.onnx_opset_version", 12))
    except Exception:
        model_dir = "data/models"
        model_name = "yolov8n.pt"
        onnx_model_name = "yolov8n.onnx"
        yolo_imgsz = 640
        onnx_opset = 12

    os.makedirs(model_dir, exist_ok=True)
    target_path = os.path.join(model_dir, onnx_model_name)

    if os.path.exists(target_path):
        print(f"[INFO] 目标文件已存在: {target_path}，跳过导出。")
        return

    print(f"正在通过 ultralytics 框架自动下载 {model_name} 并加载...")
    # 这会在当前目录下载并加载模型
    model = YOLO(model_name)

    print(f"正在将模型导出为 ONNX 格式 ({onnx_model_name})...")
    # 导出为 ONNX，这会在当前目录生成 onnx_model_name 或者是 model_dir 下
    # YOLO 默认导出格式：如果模型输入是 yolov8n.pt，导出默认会生成 yolov8n.onnx
    onnx_file_path = model.export(format="onnx", imgsz=yolo_imgsz, opset=onnx_opset)

    # 检查导出的文件路径并移动到目标 data/models 目录
    if onnx_file_path and os.path.exists(onnx_file_path):
        shutil.move(onnx_file_path, target_path)
        print(f"[SUCCESS] 成功导出 YOLO 并存放至: {target_path}")
    elif os.path.exists(onnx_model_name):
        shutil.move(onnx_model_name, target_path)
        print(f"[SUCCESS] 成功将当前目录的 {onnx_model_name} 移动至: {target_path}")
    else:
        # 兜底查找默认生成的 yolov8n.onnx
        default_onnx_name = os.path.splitext(model_name)[0] + ".onnx"
        if os.path.exists(default_onnx_name):
            shutil.move(default_onnx_name, target_path)
            print(f"[SUCCESS] 成功将默认生成的 {default_onnx_name} 移动并重命名为 {onnx_model_name} 至: {target_path}")
        else:
            print("[ERROR] 导出成功但未找到导出的 ONNX 文件！")
            sys.exit(1)

    # 清理临时下载的 pt 权重，保持工作区干净整洁
    if os.path.exists(model_name):
        os.remove(model_name)
        print(f"已清理临时 {model_name} 权重文件。")

if __name__ == "__main__":
    main()
