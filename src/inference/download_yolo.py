import os
import sys
import urllib.request


def _load_config():
    sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
    from src.config.config_manager import ConfigManager

    return ConfigManager("config.yaml")


def _require_config(config, key_path: str):
    value = config.get(key_path)
    if value in (None, ""):
        raise ValueError(f"Missing required configuration: {key_path}")
    return value


def download_yolo_onnx():
    """Download the configured ONNX detection starter model."""
    try:
        config = _load_config()
        model_dir = _require_config(config, "storage.model_dir")
        url = _require_config(config, "models.local.yolo.download_url")
        fallback_url = _require_config(config, "models.local.yolo.fallback_download_url")
        onnx_model_name = _require_config(config, "models.local.yolo.onnx_model_name")
    except Exception as config_err:
        print(f"[ERROR] Unable to load configured model download settings: {config_err}")
        return False

    os.makedirs(model_dir, exist_ok=True)

    target_path = os.path.join(model_dir, onnx_model_name)
    if os.path.exists(target_path):
        print(f"[INFO] Configured ONNX model already exists: {target_path}")
        return True

    print(
        "Downloading configured ONNX detection model...\n"
        f"Source: {url}\n"
        f"Target: {os.path.abspath(target_path)}"
    )

    def progress_callback(block_num, block_size, total_size):
        downloaded = block_num * block_size
        percent = min(100.0, downloaded * 100.0 / total_size) if total_size > 0 else 0
        sys.stdout.write(f"\rDownload progress: {percent:.2f}% ({downloaded}/{total_size} bytes)")
        sys.stdout.flush()

    try:
        opener = urllib.request.build_opener()
        opener.addheaders = [("User-Agent", "Mozilla/5.0")]
        urllib.request.install_opener(opener)

        urllib.request.urlretrieve(url, target_path, progress_callback)
        sys.stdout.write("\n")
        print(f"[SUCCESS] Model downloaded to: {target_path}")
        return True
    except Exception as err:
        print(f"\n[WARN] Primary model download failed: {err}")
        print(f"Trying fallback source: {fallback_url}")
        try:
            urllib.request.urlretrieve(fallback_url, target_path, progress_callback)
            sys.stdout.write("\n")
            print(f"[SUCCESS] Model downloaded from fallback source to: {target_path}")
            return True
        except Exception as fallback_err:
            print(f"\n[ERROR] Fallback model download failed: {fallback_err}")
            return False


if __name__ == "__main__":
    download_yolo_onnx()
