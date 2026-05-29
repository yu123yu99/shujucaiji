import os
import time
import threading
from src.config.config_manager import ConfigManager

# 全局优雅退出控制事件
_cleanup_stop_event = threading.Event()
_cleanup_thread = None

def do_cleanup(config: ConfigManager) -> int:
    """
    执行全局垃圾文件与过期目录的物理清理。
    通过读取全局配置，定期清理 data/processed/ 下的 proc_ 预览图、data/exports/ 下导出的临时 ZIP 压缩包，
    以及 data/runs/ 下残留的过期异步状态缓存 JSON 文件和训练临时目录。
    同时，扫描并清洗数据库中未登记的游离孤儿媒体文件。
    返回被清理的文件或目录总数。
    """
    now = time.time()
    cleaned_files_count = 0

    # 动态读取配置
    max_age = int(config.get("storage.cleanup.file_max_age_seconds", 7200))
    preview_max_age = int(config.get("storage.cleanup.preview_max_age_seconds", 900))
    orphan_safe_age = int(config.get("storage.cleanup.orphan_safe_age_seconds", 1800))
    temp_upload_max_age = int(config.get("storage.cleanup.temp_upload_max_age_seconds", 86400))
    
    processed_dir = os.path.abspath(config.get("storage.processed_data_dir", "data/processed"))
    export_dir = os.path.abspath(config.get("storage.export_dir", "data/exports"))
    runs_dir = os.path.abspath(config.get("storage.runs_dir", "data/runs"))
    temp_upload_dir = os.path.abspath(config.get("storage.temp_upload_dir", "data/temp_uploads"))

    # 1. 扫描并清理 data/exports/ 下的过期 zip 数据集包
    if os.path.exists(export_dir):
        for filename in os.listdir(export_dir):
            if filename.endswith(".zip"):
                file_path = os.path.join(export_dir, filename)
                try:
                    stat = os.stat(file_path)
                    if now - stat.st_mtime > max_age:
                        os.remove(file_path)
                        print(f"[Cleanup Worker] 清理过期数据集导出包: {filename}")
                        cleaned_files_count += 1
                except Exception as fe:
                    print(f"[Cleanup Worker] 尝试清理文件 {filename} 失败: {fe}")
                    
    # 2. 扫描并清理 data/processed/ 下过期预览图片/视频 (仅清理含有 proc_ 前缀的衍生文件，防止误删用户重要资产)
    if os.path.exists(processed_dir):
        for filename in os.listdir(processed_dir):
            if filename.startswith("proc_"):
                file_path = os.path.join(processed_dir, filename)
                try:
                    stat = os.stat(file_path)
                    if now - stat.st_mtime > preview_max_age:
                        os.remove(file_path)
                        print(f"[Cleanup Worker] 清理过期中间处理文件: {filename}")
                        cleaned_files_count += 1
                except Exception as fe:
                    print(f"[Cleanup Worker] 尝试清理文件 {filename} 失败: {fe}")
                    
    # 3. 扫描并清理 data/runs/ 下的过期临时任务状态 json 文件以及 YOLO 崩溃残留的临时运行文件夹，消除冗余碎片堆积
    if os.path.exists(runs_dir):
        for item in os.listdir(runs_dir):
            item_path = os.path.join(runs_dir, item)
            try:
                # 3a. 对于 video_status_*.json 文件，按修改时间直接清理
                if os.path.isfile(item_path):
                    if item.startswith("video_status_") and item.endswith(".json"):
                        stat = os.stat(item_path)
                        if now - stat.st_mtime > max_age:
                            os.remove(item_path)
                            print(f"[Cleanup Worker] 清理过期视频状态 JSON 缓存: {item}")
                            cleaned_files_count += 1
                # 3b. 对于子目录，YOLO 训练目录一般形如 runs/detect/train, runs/segment/train
                # 我们需要遍历其两级子目录来精准识别并物理删除过期的单个训练任务文件夹
                elif os.path.isdir(item_path):
                    for sub_item in os.listdir(item_path):
                        sub_path = os.path.join(item_path, sub_item)
                        if os.path.isdir(sub_path):
                            # 计算该任务文件夹（如 runs/detect/train_old）内所有文件的最晚修改时间
                            max_mtime = os.path.getmtime(sub_path)
                            for root, dirs, files in os.walk(sub_path):
                                for f in files:
                                    f_path = os.path.join(root, f)
                                    try:
                                        max_mtime = max(max_mtime, os.path.getmtime(f_path))
                                    except Exception:
                                        pass
                            # 如果该任务文件夹已经过期
                            if now - max_mtime > max_age:
                                import shutil
                                shutil.rmtree(sub_path)
                                print(f"[Cleanup Worker] 清理过期 YOLO/微调 临时运行任务目录: {item}/{sub_item}")
                                cleaned_files_count += 1
            except Exception as fe:
                print(f"[Cleanup Worker] 尝试清理 runs 中的项 {item} 失败: {fe}")
                
    # 4. 扫描清算并强制回收 data/raw/ 与 data/processed/ 中的游离“孤儿”媒体垃圾 (Orphan Files)
    db = None
    try:
        from src.db.db_manager import DBManager
        db = DBManager(config)
        db_paths = set()
        
        # A. 读取数据库登记簿中全部图片资产路径
        all_imgs = db.get_all_images()
        for img in all_imgs:
            p = img.get("local_path")
            if p:
                db_paths.add(os.path.abspath(p))
                
        # B. 读取数据库登记簿中全部视频资产路径
        from sqlalchemy import text
        with db.engine.connect() as conn:
            res = conn.execute(text("SELECT video_path, processed_video_path FROM video_tasks"))
            for row in res:
                v_path = getattr(row, "video_path", row[0] if len(row) > 0 else None)
                p_path = getattr(row, "processed_video_path", row[1] if len(row) > 1 else None)
                if v_path:
                    db_paths.add(os.path.abspath(v_path))
                if p_path:
                    db_paths.add(os.path.abspath(p_path))
                    
        # C. 执行对 data/raw 目录的物理审计与冲刷
        raw_dir = os.path.abspath(config.get("storage.raw_data_dir", "data/raw"))
        if os.path.exists(raw_dir):
            for filename in os.listdir(raw_dir):
                file_path = os.path.join(raw_dir, filename)
                abs_file_path = os.path.abspath(file_path)
                if os.path.isfile(abs_file_path):
                    # 如果该文件路径未在数据库的任何有效表项中登记过，视为孤儿
                    if abs_file_path not in db_paths:
                        try:
                            stat = os.stat(abs_file_path)
                            # 设立安全冷却锁定期，防止误杀正在被下载、处理或上传的在途文件
                            if now - stat.st_mtime > orphan_safe_age:
                                os.remove(abs_file_path)
                                print(f"[Cleanup Worker] 成功物理清理未登记游离孤儿文件 (已超过安全期): {filename}")
                                cleaned_files_count += 1
                        except Exception as fe:
                            print(f"[Cleanup Worker] 清理孤儿文件 {filename} 失败: {fe}")
                            
        # D. 执行对 data/processed 目录的物理审计与冲刷 (针对非 proc_ 前缀的无登记文件)
        if os.path.exists(processed_dir):
            for filename in os.listdir(processed_dir):
                if not filename.startswith("proc_"):
                    file_path = os.path.join(processed_dir, filename)
                    abs_file_path = os.path.abspath(file_path)
                    if os.path.isfile(abs_file_path):
                        if abs_file_path not in db_paths:
                            try:
                                stat = os.stat(abs_file_path)
                                if now - stat.st_mtime > orphan_safe_age:
                                    os.remove(abs_file_path)
                                    print(f"[Cleanup Worker] 成功物理清理处理目录下未登记游离孤儿文件 (已超过安全期): {filename}")
                                    cleaned_files_count += 1
                            except Exception as fe:
                                print(f"[Cleanup Worker] 清理处理目录下孤儿文件 {filename} 失败: {fe}")
    except Exception as orphan_err:
        print(f"[Cleanup Worker] 尝试进行数据库比对并清除孤儿垃圾失败: {orphan_err}")
    finally:
        if db is not None:
            try:
                db.Session.remove()
            except Exception:
                pass
        
    # 5. 扫描并物理清除崩盘残留的无主物理锁文件 (*.lock)
    try:
        gpu_lock_path = config.get("training.gpu_lock_file", "data/locks/finetune.lock")
        locks_dir = os.path.dirname(os.path.abspath(gpu_lock_path))
        if os.path.exists(locks_dir):
            from src.config.file_lock import CrossPlatformFileLock
            for filename in os.listdir(locks_dir):
                if filename.endswith(".lock"):
                    lock_path = os.path.join(locks_dir, filename)
                    # 实例化并尝试以非阻塞模式获取锁句柄以判定是否有进程占用
                    test_lock = CrossPlatformFileLock(lock_path)
                    if test_lock.acquire():
                        # 加锁成功，表示该锁目前处于闲置状态（无主残留锁），可以安全物理删除
                        test_lock.release()
                        try:
                            if os.path.exists(lock_path):
                                os.remove(lock_path)
                                print(f"[Cleanup Worker] 清理崩溃残留的无主物理锁文件: {filename}")
                                cleaned_files_count += 1
                        except Exception as lock_del_err:
                            print(f"[Cleanup Worker] 清理锁文件 {filename} 失败: {lock_del_err}")
    except Exception as lock_cleanup_err:
        print(f"[Cleanup Worker] 尝试清洗崩溃物理锁文件目录时发生异常: {lock_cleanup_err}")
        
    # 6. 扫描并物理强删 data/temp_uploads/ 下创建/修改时间超过限时的孤儿分片目录
    if os.path.exists(temp_upload_dir):
        import shutil
        for item in os.listdir(temp_upload_dir):
            item_path = os.path.join(temp_upload_dir, item)
            if os.path.isdir(item_path):
                try:
                    stat = os.stat(item_path)
                    if now - stat.st_mtime > temp_upload_max_age:
                        shutil.rmtree(item_path)
                        print(f"[Cleanup Worker] 清理过期断点续传临时分片目录: {item}")
                        cleaned_files_count += 1
                except Exception as fe:
                    print(f"[Cleanup Worker] 尝试清理临时分片目录 {item} 失败: {fe}")

    # 7. 扫描并自动物理剔除过期的不活跃 Worker 状态，便于多机扩展集群自愈
    try:
        from src.db.db_manager import DBManager
        import datetime
        db_mgr = DBManager(config)
        timeout = float(config.get("celery.heartbeat_timeout", 30.0))
        raw_workers = db_mgr.get_all_celery_workers()
        now_dt = datetime.datetime.utcnow()
        for w in raw_workers:
            updated_at = w["updated_at"]
            elapsed = (now_dt - updated_at).total_seconds()
            if w["status"] == "offline" or elapsed > timeout:
                db_mgr.delete_system_status(f"celery_worker_status:{w['name']}")
                print(f"[Cleanup Worker] 自动物理剔除过期离线 Celery Worker 状态: {w['name']}")
                cleaned_files_count += 1
    except Exception as worker_cleanup_err:
        print(f"[Cleanup Worker] 自动物理清理过期 Worker 状态失败: {worker_cleanup_err}")

    return cleaned_files_count

def start_cleanup_worker(config: ConfigManager) -> None:
    """
    启动全局后台垃圾文件定时清理器。
    通过读取全局配置，定期清理 data/processed/ 下 of proc_ 预览图、data/exports/ 下导出的临时 ZIP 压缩包，
    以及 data/runs/ 下残留的过期异步状态缓存 JSON 文件和临时训练目录。
    从源头上防御磁盘空间爆满引起的服务崩溃，支持优雅退出。
    """
    global _cleanup_thread
    
    # 动态读取配置
    enabled = config.get("storage.cleanup.enabled", True)
    if not enabled:
        print("[Cleanup Worker] 定时垃圾回收清理机制已被显式禁用。")
        return

    interval = int(config.get("storage.cleanup.interval_seconds", 3600))
    
    def cleanup_task():
        print(f"[Cleanup Worker] 定时清理守护线程启动。检查间隔: {interval}秒")
        # 启动时执行一次
        try:
            do_cleanup(config)
        except Exception as e:
            print(f"[Cleanup Worker] 定时清理单步执行异常: {e}")
            
        # 用 Event.wait 代替 while True + sleep，支持进程重载或关闭时秒级优雅响应退出
        while not _cleanup_stop_event.wait(interval):
            try:
                do_cleanup(config)
            except Exception as e:
                print(f"[Cleanup Worker] 定时清理单步执行异常: {e}")
        print("[Cleanup Worker] 清理线程优雅退场接收事件，成功终止。")

    _cleanup_stop_event.clear()
    _cleanup_thread = threading.Thread(target=cleanup_task, daemon=True, name="StorageCleanupWorker")
    _cleanup_thread.start()

def stop_cleanup_worker() -> None:
    """发出全局退出信号，优雅终止垃圾清理后台线程"""
    global _cleanup_thread
    print("[Cleanup Worker] 正在发送终止信号给 StorageCleanupWorker 守护线程...")
    _cleanup_stop_event.set()
