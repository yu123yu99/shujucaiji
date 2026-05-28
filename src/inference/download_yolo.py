import os
import sys
import urllib.request

def download_yolo_onnx():
    """
    自动通过高速镜像下载 yolov8n.onnx 目标检测权重，为 AI 预标注“假戏真做”提供支撑。
    """
    # 动态加载全局配置的存储目录，防止路径不一致；若独立运行则安全降级回默认相对目录
    try:
        # 将项目主目录加入 path，防止独立运行脚本时导入模块错误
        sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
        from src.config.config_manager import ConfigManager
        config = ConfigManager("config.yaml")
        model_dir = config.get("storage.model_dir", "data/models")
    except Exception:
        model_dir = "data/models"

    os.makedirs(model_dir, exist_ok=True)
    
    target_path = os.path.join(model_dir, "yolov8n.onnx")
    if os.path.exists(target_path):
        print(f"[INFO] yolov8n.onnx 已存在于: {target_path}，无需重复下载。")
        return True
        
    # YOLOv8 官方 ONNX 权重的 Ghproxy 国内高速镜像代理地址 (约 12MB)
    url = "https://mirror.ghproxy.com/https://github.com/ultralytics/assets/releases/download/v8.2.0/yolov8n.onnx"
    
    print(f"正在从高速通道下载 YOLOv8n ONNX 权重...\n源地址: {url}\n保存目标: {os.path.abspath(target_path)}")
    
    # 进度条回调
    def progress_callback(block_num, block_size, total_size):
        downloaded = block_num * block_size
        percent = min(100.0, downloaded * 100.0 / total_size) if total_size > 0 else 0
        sys.stdout.write(f"\r下载进度: {percent:.2f}% ({downloaded}/{total_size} 字节)")
        sys.stdout.flush()

    try:
        # 使用统一伪装 User-Agent，防止部分服务器拒绝 Python 默认请求头
        opener = urllib.request.build_opener()
        opener.addheaders = [('User-Agent', 'Mozilla/5.0')]
        urllib.request.install_opener(opener)
        
        urllib.request.urlretrieve(url, target_path, progress_callback)
        sys.stdout.write("\n")
        print(f"[SUCCESS] 权重下载成功，已存放至: {target_path}")
        return True
    except Exception as e:
        print(f"\n[ERROR] 权重下载失败: {e}")
        # 如果代理失败，尝试直接从官方地址下载
        fallback_url = "https://github.com/ultralytics/assets/releases/download/v8.2.0/yolov8n.onnx"
        print(f"尝试从 Github 官方直连下载...\n源地址: {fallback_url}")
        try:
            urllib.request.urlretrieve(fallback_url, target_path, progress_callback)
            sys.stdout.write("\n")
            print(f"[SUCCESS] 直连下载成功，已存放至: {target_path}")
            return True
        except Exception as ex:
            print(f"\n[ERROR] 直连下载也失败了: {ex}")
            return False

if __name__ == "__main__":
    download_yolo_onnx()
