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
    except Exception:
        model_dir = "data/models"
    os.makedirs(model_dir, exist_ok=True)
    target_path = os.path.join(model_dir, "yolov8n.onnx")

    if os.path.exists(target_path):
        print(f"[INFO] 目标文件已存在: {target_path}，跳过导出。")
        return

    print("正在通过 ultralytics 框架自动下载 yolov8n.pt 并加载...")
    # 这会在当前目录下载并加载模型
    model = YOLO("yolov8n.pt")

    print("正在将模型导出为 ONNX 格式 (yolov8n.onnx)...")
    # 导出为 ONNX，这会在当前目录生成 yolov8n.onnx 或者是 model_dir 下
    # YOLO 默认导出格式：如果模型输入是 yolov8n.pt，导出默认会生成 yolov8n.onnx
    onnx_file_path = model.export(format="onnx", imgsz=640, opset=12)

    # 检查导出的文件路径并移动到目标 data/models 目录
    if onnx_file_path and os.path.exists(onnx_file_path):
        shutil.move(onnx_file_path, target_path)
        print(f"[SUCCESS] 成功导出 YOLOv8n 并存放至: {target_path}")
    elif os.path.exists("yolov8n.onnx"):
        shutil.move("yolov8n.onnx", target_path)
        print(f"[SUCCESS] 成功将当前目录的 yolov8n.onnx 移动至: {target_path}")
    else:
        print("[ERROR] 导出成功但未找到导出的 ONNX 文件文件！")
        sys.exit(1)

    # 清理临时下载的 pt 权重，保持工作区干净整洁
    if os.path.exists("yolov8n.pt"):
        os.remove("yolov8n.pt")
        print("已清理临时 pt 权重文件。")

if __name__ == "__main__":
    main()
