import os
import shutil
import sys


def _load_config():
    sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
    from src.config.config_manager import ConfigManager

    return ConfigManager("config.yaml")


def _require_config(config, key_path: str):
    value = config.get(key_path)
    if value in (None, ""):
        raise ValueError(f"Missing required configuration: {key_path}")
    return value


def main():
    try:
        from ultralytics import YOLO
    except ImportError:
        print("[ERROR] Unable to import ultralytics. Install it before exporting a YOLO-compatible model.")
        sys.exit(1)

    try:
        config = _load_config()
        model_dir = _require_config(config, "storage.model_dir")
        model_name = _require_config(config, "models.local.yolo.model_name")
        onnx_model_name = _require_config(config, "models.local.yolo.onnx_model_name")
        yolo_imgsz = int(_require_config(config, "inference.model_export.yolo_image_size"))
        onnx_opset = int(_require_config(config, "inference.model_export.onnx_opset_version"))
    except Exception as config_err:
        print(f"[ERROR] Unable to load configured YOLO export settings: {config_err}")
        sys.exit(1)

    os.makedirs(model_dir, exist_ok=True)
    target_path = os.path.join(model_dir, onnx_model_name)

    if os.path.exists(target_path):
        print(f"[INFO] Target ONNX model already exists: {target_path}")
        return

    print(f"Loading configured YOLO-compatible source model: {model_name}")
    model = YOLO(model_name)

    print(f"Exporting configured model to ONNX: {onnx_model_name}")
    onnx_file_path = model.export(format="onnx", imgsz=yolo_imgsz, opset=onnx_opset)

    if onnx_file_path and os.path.exists(onnx_file_path):
        shutil.move(onnx_file_path, target_path)
        print(f"[SUCCESS] Exported ONNX model to: {target_path}")
    elif os.path.exists(onnx_model_name):
        shutil.move(onnx_model_name, target_path)
        print(f"[SUCCESS] Moved generated ONNX model to: {target_path}")
    else:
        generated_onnx_name = os.path.splitext(model_name)[0] + ".onnx"
        if os.path.exists(generated_onnx_name):
            shutil.move(generated_onnx_name, target_path)
            print(f"[SUCCESS] Moved generated ONNX model to: {target_path}")
        else:
            print("[ERROR] Export finished but no ONNX artifact was found.")
            sys.exit(1)

    if os.path.exists(model_name):
        os.remove(model_name)
        print(f"Removed temporary source model file: {model_name}")


if __name__ == "__main__":
    main()
