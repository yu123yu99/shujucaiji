import os
import cv2
import time
import uuid
import datetime
import threading
import numpy as np
from typing import Dict, Any, List
from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks, Request
from pydantic import BaseModel

from src.config.config_manager import ConfigManager
from src.api.rate_limiter import heavy_rate_limiter
from src.api.dependencies import get_config, get_db
from src.db.db_manager import DBManager
from src.security.auth import require_admin_access
from src.storage.quarantine import QuarantineManager

router = APIRouter(prefix="/archive", tags=["archive"])

# 线程安全锁及全局审计任务状态
audit_tasks_lock = threading.Lock()
AUDIT_TASKS: Dict[str, Dict[str, Any]] = {}
LATEST_REPORT: Dict[str, Any] = {}

class AuditRequest(BaseModel):
    path: str = "" # 可空，默认使用数据库中的资产
    retention_days: int = 30 # 过期数据清理天数，默认30天
    blur_threshold: float = None # 模糊度方差阈值，默认读取配置 100.0
    duplicate_threshold: int = None # 去重海明距离阈值，默认读取配置 5

# 基础信息熵计算
def calculate_shannon_entropy(image: np.ndarray) -> float:
    """计算图像灰度直方图的香农熵，作为图像特征复杂度的关键度量"""
    if image is None or image.size == 0:
        return 0.0
    if len(image.shape) == 3:
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    else:
        gray = image
    hist = cv2.calcHist([gray], [0], None, [256], [0, 256])
    hist_norm = hist.ravel() / hist.sum()
    non_zero_hist = hist_norm[hist_norm > 0]
    if len(non_zero_hist) == 0:
        return 0.0
    entropy = -np.sum(non_zero_hist * np.log2(non_zero_hist))
    return float(entropy)

# 物理过期数据清理
def run_expiration_cleanup(config: ConfigManager, db: DBManager, retention_days: int) -> int:
    """清理临时上传分片，并且物理删除在数据库中 discarded 的过期文件及记录"""
    cleaned_count = 0
    now = datetime.datetime.utcnow()
    cutoff_time = now - datetime.timedelta(days=retention_days)
    quarantine = QuarantineManager(config)

    # 1. 清理临时分片上传目录
    temp_upload_dir = config.get("storage.temp_upload_dir", "data/temp_uploads")
    if os.path.exists(temp_upload_dir):
        temp_max_age = float(config.get("storage.cleanup.temp_upload_max_age_seconds", 86400))
        for filename in os.listdir(temp_upload_dir):
            file_path = os.path.join(temp_upload_dir, filename)
            try:
                # 获取修改时间
                mtime = datetime.datetime.fromtimestamp(os.path.getmtime(file_path))
                if (now - mtime).total_seconds() > temp_max_age:
                    quarantine.quarantine(file_path, reason="expired_archive_upload")
                    cleaned_count += 1
            except Exception as e:
                print(f"[Archive Clean] Failed to remove temp upload item {file_path}: {e}")

    # 2. 清理数据库中状态为 discarded 且早于 cutoff_time 的图像
    session = db.Session()
    try:
        from src.db.models import ImageModel
        discarded_images = session.query(ImageModel).filter(
            ImageModel.status == 'discarded',
            ImageModel.created_at < cutoff_time
        ).all()

        for img in discarded_images:
            file_path = img.local_path
            # 物理删除文件
            if file_path and os.path.exists(file_path):
                try:
                    quarantine.quarantine(file_path, reason="expired_discarded_image")
                except OSError as e:
                    print(f"[Archive Clean] Failed to delete physical file {file_path}: {e}")
            # 数据库记录删除
            session.delete(img)
            cleaned_count += 1
        session.commit()
    except Exception as e:
        session.rollback()
        print(f"[Archive Clean] Error during db expiration cleanup: {e}")
    finally:
        db.Session.remove()

    return cleaned_count

# aHash 与海明距离计算工具，用以去重
def compute_ahash(image: np.ndarray) -> str:
    """计算图像 8x8 感知哈希指纹"""
    if image is None or image.size == 0:
        return ""
    if len(image.shape) == 3:
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    else:
        gray = image
    resized = cv2.resize(gray, (8, 8), interpolation=cv2.INTER_AREA)
    avg = resized.mean()
    hash_bits = (resized > avg).astype(int).flatten()
    hex_str = ""
    for i in range(0, 64, 4):
        nibble = hash_bits[i:i+4]
        val = sum(b * (2 ** (3 - idx)) for idx, b in enumerate(nibble))
        hex_str += f"{val:x}"
    return hex_str

def hamming_distance(hash1: str, hash2: str) -> int:
    if not hash1 or not hash2:
        return 999
    bin1 = bin(int(hash1, 16))[2:].zfill(64)
    bin2 = bin(int(hash2, 16))[2:].zfill(64)
    return sum(c1 != c2 for c1, c2 in zip(bin1, bin2))

# 异步后台审计任务核心逻辑
def execute_audit_task(task_id: str, config: ConfigManager, db: DBManager, req: AuditRequest):
    # 初始化限值参数，读取自全局配置或请求输入，消除硬编码
    blur_threshold = req.blur_threshold if req.blur_threshold is not None else float(config.get("processors.blur_detection.default_threshold", 100.0))
    dup_threshold = req.duplicate_threshold if req.duplicate_threshold is not None else int(config.get("processors.duplicate_detection.default_threshold", 5))

    with audit_tasks_lock:
        AUDIT_TASKS[task_id] = {
            "status": "cleaning",
            "progress": 5,
            "message": "开始执行过期数据清理 Pipeline...",
            "stats": {},
            "report_data": []
        }

    try:
        # Step 1: 清理过期物理垃圾
        cleaned_files = run_expiration_cleanup(config, db, req.retention_days)

        with audit_tasks_lock:
            AUDIT_TASKS[task_id]["status"] = "auditing"
            AUDIT_TASKS[task_id]["progress"] = 20
            AUDIT_TASKS[task_id]["message"] = "过期清理完毕，已物理释放并同步废弃文件。正在对数据集实施去重、模糊与复杂度审计..."

        # Step 2: 获取需要审计的图片列表
        images_list = []
        if req.path and os.path.exists(req.path):
            # 对指定文件夹进行扫描并提取
            valid_exts = ('.jpg', '.jpeg', '.png', '.bmp', '.webp')
            idx = 1
            for root_dir, _, files in os.walk(req.path):
                for f in files:
                    if f.lower().endswith(valid_exts):
                        full_path = os.path.join(root_dir, f)
                        images_list.append({
                            "id": idx,
                            "filename": f,
                            "local_path": full_path
                        })
                        idx += 1
        else:
            # 默认对数据库中全部状态正常的图片资产进行批量审计
            db_images = db.get_all_images()
            for r in db_images:
                if r.get("status") != "discarded":
                    images_list.append({
                        "id": r.get("id"),
                        "filename": r.get("filename"),
                        "local_path": r.get("local_path")
                    })

        total = len(images_list)
        if total == 0:
            with audit_tasks_lock:
                AUDIT_TASKS[task_id]["status"] = "completed"
                AUDIT_TASKS[task_id]["progress"] = 100
                AUDIT_TASKS[task_id]["message"] = "未检测到有效图像数据，审计完成。"
                AUDIT_TASKS[task_id]["stats"] = {
                    "total_checked": 0,
                    "duplicates_found": 0,
                    "blurry_found": 0,
                    "expired_cleaned": cleaned_files
                }
            return

        # 增量去重比对结构，内存中维护的临时 BK-Tree 模拟
        processed_hashes: List[Dict[str, Any]] = [] # 存储结构 {"id": img_id, "hash": hex_hash}
        duplicates_found = 0
        blurry_found = 0
        report_data = []

        for count, img in enumerate(images_list):
            img_id = img["id"]
            filename = img["filename"]
            local_path = img["local_path"]

            # 读取物理文件
            if not os.path.exists(local_path):
                continue

            image = cv2.imread(local_path)
            if image is None:
                continue

            # 1) 计算 aHash
            curr_hash = compute_ahash(image)

            # 2) 相似度排重
            is_duplicate = False
            dup_with_id = None
            for prev in processed_hashes:
                d = hamming_distance(curr_hash, prev["hash"])
                if d <= dup_threshold:
                    is_duplicate = True
                    dup_with_id = prev["id"]
                    break

            if is_duplicate:
                duplicates_found += 1
            else:
                processed_hashes.append({"id": img_id, "hash": curr_hash})

            # 3) 模糊度计算（拉普拉斯方差）
            if len(image.shape) == 3:
                gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
            else:
                gray = image
            blur_var = cv2.Laplacian(gray, cv2.CV_64F).var()
            is_blurry = blur_var < blur_threshold
            if is_blurry:
                blurry_found += 1

            # 4) 香农熵复杂度评估
            entropy = calculate_shannon_entropy(image)

            # 组合单张图片元数据
            report_data.append({
                "id": img_id,
                "filename": filename,
                "blurriness": round(float(blur_var), 2),
                "entropy": round(float(entropy), 3),
                "is_duplicate": is_duplicate,
                "duplicate_with": dup_with_id,
                "is_blurry": is_blurry
            })

            # 刷新任务进度
            prog = int(20 + 75 * (count + 1) / total)
            if (count + 1) % max(1, total // 10) == 0 or (count + 1) == total:
                with audit_tasks_lock:
                    AUDIT_TASKS[task_id]["progress"] = prog
                    AUDIT_TASKS[task_id]["message"] = f"正在审计图片: {count + 1}/{total}..."

        stats = {
            "total_checked": total,
            "duplicates_found": duplicates_found,
            "blurry_found": blurry_found,
            "expired_cleaned": cleaned_files
        }

        global LATEST_REPORT
        with audit_tasks_lock:
            AUDIT_TASKS[task_id]["status"] = "completed"
            AUDIT_TASKS[task_id]["progress"] = 100
            AUDIT_TASKS[task_id]["message"] = "数据清洗归档与健康审计 Pipeline 运行完毕。"
            AUDIT_TASKS[task_id]["stats"] = stats
            AUDIT_TASKS[task_id]["report_data"] = report_data

            # 将最后一次报告结果缓存于内存，以便直接获取大屏展示
            LATEST_REPORT = {
                "timestamp": datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
                "stats": stats,
                "report_data": report_data
            }

    except Exception as e:
        print(f"[Archive Audit Error] Task {task_id} failed: {e}")
        with audit_tasks_lock:
            AUDIT_TASKS[task_id]["status"] = "failed"
            AUDIT_TASKS[task_id]["message"] = f"归档清洗 Pipeline 异常中止: {str(e)}"


@router.post(
    "/audit",
    dependencies=[Depends(heavy_rate_limiter), Depends(require_admin_access)],
)
def start_audit_pipeline(req: AuditRequest, background_tasks: BackgroundTasks, request: Request):
    """一键触发数据归档清理与健康审计 Pipeline，启动后台线程异步计算以防网关超时"""
    task_id = str(uuid.uuid4())

    config = get_config(request)
    db = get_db(request)

    background_tasks.add_task(execute_audit_task, task_id, config, db, req)

    return {
        "success": True,
        "task_id": task_id,
        "message": "清洗与健康审计 Pipeline 已提交后台执行"
    }


@router.get("/audit/status")
def get_audit_status(task_id: str):
    """根据任务 ID 查询归档健康审计的后台计算进度与数据"""
    with audit_tasks_lock:
        task_info = AUDIT_TASKS.get(task_id)

    if not task_info:
        raise HTTPException(status_code=404, detail="未查询到指定的归档审计任务")

    return task_info


@router.get("/audit/report")
def get_latest_audit_report():
    """获取系统最近一次归档审计健康度可视化大屏所需的数据报表"""
    global LATEST_REPORT
    if not LATEST_REPORT:
        # 如果尚未执行过，返回默认空结果，防止前端直接报错
        return {
            "timestamp": "N/A",
            "stats": {
                "total_checked": 0,
                "duplicates_found": 0,
                "blurry_found": 0,
                "expired_cleaned": 0
            },
            "report_data": []
        }
    return LATEST_REPORT
