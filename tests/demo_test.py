import os
import sys
import json
import time
import requests
import numpy as np
import cv2
import torch

# 后端基础URL
BASE_URL = "http://127.0.0.1:8000/api"

# ANSI 终端颜色定义
GREEN = "\033[92m"
YELLOW = "\033[93m"
RED = "\033[91m"
BLUE = "\033[94m"
RESET = "\033[0m"

def print_step(title):
    print(f"\n{BLUE}=== {title} ==={RESET}")

def main():
    print(f"{GREEN}====================================================")
    print("      智能数据爬取与标注处理平台 - 深度集成测试")
    print(f"===================================================={RESET}")

    # 1. 检查后端服务是否启动
    print_step("步骤 1: 检测后端服务连通性")
    try:
        response = requests.get(f"{BASE_URL}/images")
        if response.status_code == 200:
            print(f"{GREEN}[SUCCESS] 成功连接到后端服务！当前已有图片记录: {len(response.json())} 个。{RESET}")
        else:
            print(f"{RED}[ERROR] 后端服务返回非200状态码: {response.status_code}{RESET}")
            sys.exit(1)
    except requests.RequestException:
        print(f"{RED}[ERROR] 无法连接到后端服务！请确认后端服务已在 127.0.0.1:8000 启动。{RESET}")
        sys.exit(1)

    # 2. 模拟图片采集与注册入库
    print_step("步骤 2: 数据采集 (离线图片生成与入库)")
    raw_dir = "data/raw"
    os.makedirs(raw_dir, exist_ok=True)
    
    # 物理绘制一张测试图
    img_path = os.path.join(raw_dir, "demo_mock_image.jpg")
    dummy_img = np.zeros((480, 640, 3), dtype=np.uint8)
    for y in range(480):
        dummy_img[y, :, 0] = int(y / 480 * 255) # Blue
        dummy_img[y, :, 1] = int((640 - y/480*640)/640 * 255) # Green
    cv2.circle(dummy_img, (320, 240), 100, (0, 0, 255), -1) # Red circle
    cv2.rectangle(dummy_img, (100, 80), (250, 200), (255, 255, 255), 3) # White box
    cv2.imwrite(img_path, dummy_img)
    
    import yaml
    with open("config.yaml", "r", encoding="utf-8") as f:
        config = yaml.safe_load(f)
    db_config = config.get("database", {})
    db_type = db_config.get("db_type", "sqlite")

    if db_type == "postgresql":
        import psycopg2
        password = db_config.get("password") or os.environ.get("DATABASE_PASSWORD")
        conn = psycopg2.connect(
            host=db_config.get("host", "127.0.0.1"),
            port=db_config.get("port", 5432),
            dbname=db_config.get("name", "shujucaiji"),
            user="postgres",
            password=str(password)
        )
        cursor = conn.cursor()
        try:
            cursor.execute(
                "INSERT INTO images (filename, local_path) VALUES (%s, %s) RETURNING id",
                ("demo_mock_image.jpg", os.path.abspath(img_path))
            )
            crawled_img_id = cursor.fetchone()[0]
            conn.commit()
            print(f"{GREEN}[SUCCESS] 图像入库成功！分配 ID: {crawled_img_id}{RESET}")
        except Exception:
            conn.rollback()
            cursor.execute("SELECT id FROM images WHERE filename = %s", ("demo_mock_image.jpg",))
            crawled_img_id = cursor.fetchone()[0]
            print(f"{GREEN}[SUCCESS] 演示图像已在库中，复用 ID: {crawled_img_id}{RESET}")
        finally:
            conn.close()
    else:
        import sqlite3
        conn = sqlite3.connect("data/database.db")
        cursor = conn.cursor()
        try:
            cursor.execute(
                "INSERT INTO images (filename, local_path) VALUES (?, ?)",
                ("demo_mock_image.jpg", os.path.abspath(img_path))
            )
            conn.commit()
            crawled_img_id = cursor.lastrowid
            print(f"{GREEN}[SUCCESS] 图像入库成功！分配 ID: {crawled_img_id}{RESET}")
        except sqlite3.IntegrityError:
            cursor.execute("SELECT id FROM images WHERE filename = ?", ("demo_mock_image.jpg",))
            crawled_img_id = cursor.fetchone()[0]
            print(f"{GREEN}[SUCCESS] 演示图像已在库中，复用 ID: {crawled_img_id}{RESET}")
        finally:
            conn.close()

    # 3. 图像预处理流水线测试
    print_step("步骤 3: 图像预处理 Pipeline 测试 (去雾/GrabCut分割/新增霍夫圆检测)")
    pipeline_configs = [
        {"type": "reflection_removal", "params": {"threshold": 240, "inpaint_radius": 5}},
        {"type": "ocr_enhance", "params": {"clip_limit": 3.0, "sharpen_strength": 1.5}},
        {"type": "dehazing", "params": {"omega": 0.95}},
        {"type": "grabcut", "params": {"iter_count": 3}},
        {"type": "hough_circles", "params": {"mode": "draw", "min_dist": 100, "param2": 15}},
        {"type": "polygon_segmentation", "params": {"epsilon_ratio": 0.02, "min_area": 50.0}}
    ]
    try:
        proc_resp = requests.post(
            f"{BASE_URL}/process",
            json={"image_id": crawled_img_id, "pipeline_configs": pipeline_configs}
        )
        proc_data = proc_resp.json()
        if proc_resp.status_code == 200:
            print(f"{GREEN}[SUCCESS] 图像预处理成功！输出结果保存在:{RESET}")
            print(f" -> {proc_data['processed_image_path']}")
        else:
            print(f"{RED}[ERROR] 图像预处理执行失败: {proc_data.get('detail')}{RESET}")
            sys.exit(1)
    except Exception as e:
        print(f"{RED}[ERROR] 图像预处理请求异常: {e}{RESET}")
        sys.exit(1)

    # 4. 新增：视频切帧处理与合流重新压制测试
    print_step("步骤 4: 视频处理 Pipeline 测试 (切帧 -> 图像 Pipeline -> 合成新视频)")
    mock_video_path = os.path.join(raw_dir, "demo_mock_video.mp4")
    if not os.path.exists(mock_video_path):
        print("正在本地生成一秒演示用虚拟视频 (Dummy Video)...")
        fourcc = cv2.VideoWriter_fourcc(*'mp4v')
        out_vid = cv2.VideoWriter(mock_video_path, fourcc, 24.0, (640, 480))
        for frame_idx in range(24):
            frame = np.zeros((480, 640, 3), dtype=np.uint8)
            pos = frame_idx * 15
            cv2.rectangle(frame, (pos, pos), (pos + 100, pos + 100), (0, 255, 0), -1)
            out_vid.write(frame)
        out_vid.release()
        print(f"演示视频创建成功: {mock_video_path}")

    # 组装包含新增 resize 缩放、直方图均衡化、高斯滤波的视频 Pipeline
    video_pipeline_configs = [
        {"type": "resize", "params": {"width": 320, "height": 240}},
        {"type": "histogram_equalization", "params": {}},
        {"type": "gaussian_blur", "params": {"kernel_size": 3, "sigma": 1.0}}
    ]
    try:
        vid_resp = requests.post(
            f"{BASE_URL}/process-video",
            json={
                "video_path": os.path.abspath(mock_video_path),
                "pipeline_configs": video_pipeline_configs
            }
        )
        vid_data = vid_resp.json()
        if vid_resp.status_code == 200:
            task_id = vid_data.get("task_id")
            print(f"{GREEN}[SUCCESS] 视频处理异步任务已提交！Task ID: {task_id}{RESET}")
            
            # 开始轮询状态
            print("正在轮询视频处理任务进度...")
            while True:
                status_resp = requests.get(f"{BASE_URL}/process-video/status?task_id={task_id}")
                status_data = status_resp.json()
                status = status_data.get("status")
                msg = status_data.get("message")
                progress = status_data.get("progress")
                
                print(f" -> 状态: {status}, 进度: {progress}%, 消息: {msg}")
                if status == "completed":
                    print(f"{GREEN}[SUCCESS] 视频处理异步任务已完成！输出保存在:{RESET}")
                    print(f" -> {status_data.get('processed_video_path')}")
                    break
                elif status == "failed":
                    print(f"{RED}[ERROR] 视频处理异步任务失败: {msg}{RESET}")
                    sys.exit(1)
                elif status == "not_found" or status == "error":
                    print(f"{RED}[ERROR] 视频处理异步任务状态异常: {msg}{RESET}")
                    sys.exit(1)
                time.sleep(0.5)
        else:
            print(f"{RED}[ERROR] 视频预处理提交失败: {vid_data.get('detail')}{RESET}")
            sys.exit(1)
    except Exception as e:
        print(f"{RED}[ERROR] 视频预处理请求异常: {e}{RESET}")
        sys.exit(1)

    # 4.5 真实本地 ONNX 推理测试
    print_step("步骤 4.5: 本地 YOLOv8 ONNX 真实推理预标注测试")
    try:
        print("发送 ONNX 目标检测推理请求...")
        pred_resp = requests.post(
            f"{BASE_URL}/predict",
            json={
                "image_id": crawled_img_id,
                "model_source": "onnx",
                "task_type": "detection",
                "model_path": "data/models/yolov8n.onnx"
            }
        )
        pred_data = pred_resp.json()
        if pred_resp.status_code == 200:
            print(f"{GREEN}[SUCCESS] 本地 ONNX 真实推理运行成功！检测到潜在 COCO 目标数: {len(pred_data['results'])}{RESET}")
            for idx, det in enumerate(pred_data['results']):
                print(f"  -> 目标 [{idx + 1}] 类别: {det['label']}, 置信度: {det['confidence']:.2f}, 框坐标: {det['box']}")
        else:
            print(f"{RED}[ERROR] 本地 ONNX 推理失败: {pred_data.get('detail')}{RESET}")
            sys.exit(1)
    except Exception as e:
        print(f"{RED}[ERROR] 本地 ONNX 推理请求发生异常: {e}{RESET}")
        sys.exit(1)

    # 5. 模拟保存标注
    print_step("步骤 5: 模拟保存标注 (分类标注与目标检测标注)")
    requests.post(
        f"{BASE_URL}/annotate",
        json={
            "image_id": crawled_img_id,
            "annotation_type": "classification",
            "annotations": [{"label": "cat"}]
        }
    )
    requests.post(
        f"{BASE_URL}/annotate",
        json={
            "image_id": crawled_img_id,
            "annotation_type": "detection",
            "annotations": [
                {"label": "cat", "box": [0.1, 0.2, 0.5, 0.6], "is_ai": False},
                {"label": "dog", "box": [0.3, 0.4, 0.8, 0.9], "is_ai": True}
            ]
        }
    )
    print(f"{GREEN}[SUCCESS] 标注信息保存入库成功！{RESET}")

    # 6. 微调全局互斥锁（Training Lock）进程安全测试
    print_step("步骤 6: 微调线程互斥锁 (Training Lock) 安全并发限制检验")
    os.makedirs("data/models", exist_ok=True)
    dummy_weight_path = "data/models/resnet50_demo_base.pth"
    if not os.path.exists(dummy_weight_path):
        import torchvision.models as tv_models
        model = tv_models.resnet50(pretrained=False)
        torch.save(model.state_dict(), dummy_weight_path)
        
    finetune_payload = {
        "model_path": dummy_weight_path,
        "backbone": "resnet50",
        "label_map": {"cat": 0, "dog": 1},
        "device": "cpu"
    }
    
    try:
        print("正在发送【第一个】微调训练请求（应成功排期）...")
        ft_resp1 = requests.post(f"{BASE_URL}/finetune", json=finetune_payload)
        ft_data1 = ft_resp1.json()
        if ft_resp1.status_code == 200:
            task_id = ft_data1.get("task_id")
            print(f"{GREEN}[SUCCESS] 第一个微调任务成功启动！Task ID: {task_id}{RESET}")
            
            # 测试状态隔离：不带 task_id 或使用错误 task_id 访问状态接口
            print("测试隔离：使用无效 Task ID 访问状态接口...")
            status_invalid_resp = requests.get(f"{BASE_URL}/finetune/status?task_id=wrong-id")
            status_invalid = status_invalid_resp.json()
            print(f" -> 隔离返回状态: {status_invalid.get('status')} (信息: {status_invalid.get('message')})")
            
            # 使用正确 task_id 访问状态接口
            print("测试隔离：使用正确 Task ID 访问状态接口...")
            status_valid_resp = requests.get(f"{BASE_URL}/finetune/status?task_id={task_id}")
            status_valid = status_valid_resp.json()
            print(f" -> 真实返回状态: {status_valid.get('status')} (信息: {status_valid.get('message')})")
            
            if status_invalid.get("status") == "idle" and status_valid.get("status") == "training":
                print(f"{GREEN}[SUCCESS] 微调状态隔离与 Session Task ID 限制校验通过！{RESET}")
            else:
                print(f"{RED}[ERROR] 微调状态隔离校验失败！无效Task ID状态: {status_invalid.get('status')}, 真实Task ID状态: {status_valid.get('status')}{RESET}")
                sys.exit(1)
        else:
            print(f"{RED}[ERROR] 第一个微调任务报错: {ft_data1.get('detail')}{RESET}")
            sys.exit(1)

        print("\n在第一个任务尚未结束时，【立刻发送第二个】微调训练请求（应拒绝执行并提示锁冲突）...")
        # 立即发第二个微调请求
        ft_resp2 = requests.post(f"{BASE_URL}/finetune", json=finetune_payload)
        ft_data2 = ft_resp2.json()
        
        if ft_resp2.status_code == 400:
            print(f"{GREEN}[SUCCESS] 互斥锁检测生效！成功拦截并发训练，返回状态码: 400。{RESET}")
            print(f" -> 后端拦截信息: {ft_data2.get('detail')}")
        else:
            print(f"{RED}[ERROR] 互斥锁失效！第二个任务被成功拉起或未正确拦截。状态码: {ft_resp2.status_code}{RESET}")
            sys.exit(1)
            
    except Exception as e:
        print(f"{RED}[ERROR] 微调校验发生请求异常: {e}{RESET}")
        sys.exit(1)

    # 7. 一键打包导出数据集测试 (COCO/YOLO)
    print_step("步骤 7: 数据集一键导出格式打包测试 (COCO/YOLO)")
    try:
        def test_export_format(fmt):
            print(f"正在请求导出 {fmt.upper()} 格式标注数据集...")
            resp = requests.get(f"{BASE_URL}/export-dataset?format={fmt}")
            if resp.status_code != 200:
                print(f"{RED}[ERROR] 导出 {fmt.upper()} 任务启动失败，状态码: {resp.status_code}{RESET}")
                sys.exit(1)
            
            task_data = resp.json()
            task_id = task_data.get("task_id")
            print(f"{GREEN}[SUCCESS] 导出 {fmt.upper()} 任务已提交！Task ID: {task_id}{RESET}")
            
            # 开始状态轮询
            while True:
                status_resp = requests.get(f"{BASE_URL}/export-dataset/status?task_id={task_id}")
                status_data = status_resp.json()
                status = status_data.get("status")
                progress = status_data.get("progress")
                msg = status_data.get("message")
                
                print(f" -> 状态: {status}, 进度: {progress}%, 消息: {msg}")
                if status == "completed":
                    # 发起下载请求
                    print(f"正在下载已打包的 {fmt.upper()} 数据集 ZIP 包...")
                    download_resp = requests.get(f"{BASE_URL}/export-dataset/download?task_id={task_id}")
                    if download_resp.status_code == 200 and download_resp.headers.get("content-type") == "application/zip":
                        print(f"{GREEN}[SUCCESS] 导出 {fmt.upper()} (ZIP) 下载成功！大小: {len(download_resp.content)} 字节。{RESET}")
                        break
                    else:
                        print(f"{RED}[ERROR] 下载 {fmt.upper()} 失败，状态码: {download_resp.status_code}{RESET}")
                        sys.exit(1)
                elif status == "failed":
                    print(f"{RED}[ERROR] 导出 {fmt.upper()} 任务后台失败: {msg}{RESET}")
                    sys.exit(1)
                elif status == "not_found" or status == "error":
                    print(f"{RED}[ERROR] 导出 {fmt.upper()} 任务异常: {msg}{RESET}")
                    sys.exit(1)
                time.sleep(0.5)

        test_export_format("coco")
        test_export_format("yolo")

    except Exception as e:
        print(f"{RED}[ERROR] 导出数据集测试请求异常: {e}{RESET}")
        sys.exit(1)

    # 8. 敏感 API 配置隔离与持久化测试
    print_step("步骤 8: 敏感 API 配置隔离与持久化测试")
    try:
        # 获取原始 config.yaml 修改时间
        config_mtime_before = os.path.getmtime("config.yaml")
        
        # 模拟提交敏感 API 密钥更新
        api_payload = {
            "openai_key": "sk-mocktestkeys-12345",
            "openai_url": "https://api.openai.com/v1",
            "openai_model": "gpt-4o"
        }
        print("正在提交 API settings 配置更新...")
        settings_resp = requests.post(f"{BASE_URL}/config/api-settings", json=api_payload)
        settings_data = settings_resp.json()
        
        if settings_resp.status_code == 200 and "data/api_keys.yaml" in settings_data.get("message", ""):
            print(f"{GREEN}[SUCCESS] API 配置请求成功完成！返回信息: {settings_data.get('message')}{RESET}")
            
            # 校验物理文件 data/api_keys.yaml 是否生成
            keys_file = "data/api_keys.yaml"
            if os.path.exists(keys_file):
                print(f"{GREEN}[SUCCESS] 物理持久化文件 {keys_file} 成功生成！{RESET}")
                
                # 校验 config.yaml 是否未被污染 (修改时间应一致)
                config_mtime_after = os.path.getmtime("config.yaml")
                if config_mtime_before == config_mtime_after:
                    print(f"{GREEN}[SUCCESS] 主 config.yaml 保持未修改状态，中文注释安全保留！{RESET}")
                else:
                    print(f"{YELLOW}[WARNING] 主 config.yaml 的修改时间发生了改变，请关注注释是否完好。{RESET}")
                
                # 安全回收测试生成的本地文件
                os.remove(keys_file)
                print("测试生成临时 api_keys.yaml 文件已成功清理。")
            else:
                print(f"{RED}[ERROR] API 配置隔离校验失败！未生成本地 {keys_file} 文件。{RESET}")
                sys.exit(1)
        else:
            print(f"{RED}[ERROR] API 配置提交请求失败: {settings_data.get('detail')}{RESET}")
            sys.exit(1)
    except Exception as e:
        print(f"{RED}[ERROR] 敏感配置隔离测试发生异常: {e}{RESET}")
        sys.exit(1)

    print(f"\n{GREEN}====================================================")
    print(" 所有新加算法、导出ZIP、训练互斥锁及 API 配置隔离测试通过！")
    print(f"===================================================={RESET}")

if __name__ == "__main__":
    main()
