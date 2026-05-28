import os
import time
import threading
from src.config.config_manager import ConfigManager

# 全局优雅退出控制事件
_cleanup_stop_event = threading.Event()
_cleanup_thread = None

def start_cleanup_worker(config: ConfigManager) -> None:
    """
    启动全局后台垃圾文件定时清理器。
    通过读取全局配置，定期清理 data/processed/ 下的 proc_ 预览图、data/exports/ 下导出的临时 ZIP 压缩包，
    以及 data/runs/ 下残留的过期异步状态缓存 JSON 文件。
    从源头上防御磁盘空间爆满引起的服务崩溃，支持优雅退出。
    """
    global _cleanup_thread
    
    # 动态读取配置
    enabled = config.get("storage.cleanup.enabled", True)
    if not enabled:
        print("[Cleanup Worker] 定时垃圾回收清理机制已被显式禁用。")
        return

    interval = int(config.get("storage.cleanup.interval_seconds", 3600))
    max_age = int(config.get("storage.cleanup.file_max_age_seconds", 7200))
    
    processed_dir = os.path.abspath(config.get("storage.processed_data_dir", "data/processed"))
    export_dir = os.path.abspath(config.get("storage.export_dir", "data/exports"))
    runs_dir = os.path.abspath(config.get("storage.runs_dir", "data/runs"))

    def do_cleanup():
        try:
            now = time.time()
            cleaned_files_count = 0
            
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
                            if now - stat.st_mtime > max_age:
                                os.remove(file_path)
                                print(f"[Cleanup Worker] 清理过期中间处理文件: {filename}")
                                cleaned_files_count += 1
                        except Exception as fe:
                            print(f"[Cleanup Worker] 尝试清理文件 {filename} 失败: {fe}")
                            
            # 3. 扫描并清理 data/runs/ 下的过期临时任务状态 json 文件，消除冗余碎片堆积
            if os.path.exists(runs_dir):
                for filename in os.listdir(runs_dir):
                    if filename.startswith("video_status_") and filename.endswith(".json"):
                        file_path = os.path.join(runs_dir, filename)
                        try:
                            stat = os.stat(file_path)
                            if now - stat.st_mtime > max_age:
                                os.remove(file_path)
                                print(f"[Cleanup Worker] 清理过期视频状态 JSON 缓存: {filename}")
                                cleaned_files_count += 1
                        except Exception as fe:
                            print(f"[Cleanup Worker] 尝试清理文件 {filename} 失败: {fe}")
                            
            # 4. 扫描清算并强制回收 data/raw/ 与 data/processed/ 中的游离“孤儿”媒体垃圾 (Orphan Files)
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
                    res = conn.execute(text("SELECT local_path, processed_path FROM video_tasks"))
                    for row in res:
                        if row[0]:
                            db_paths.add(os.path.abspath(row[0]))
                        if row[1]:
                            db_paths.add(os.path.abspath(row[1]))
                            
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
                                    # 设立 30 分钟 (1800s) 的安全冷却锁定期，防止误杀正在被下载、处理或上传的在途文件
                                    if now - stat.st_mtime > 1800:
                                        os.remove(abs_file_path)
                                        print(f"[Cleanup Worker] 成功物理清理未登记游离孤儿文件 (已超过30分钟安全期): {filename}")
                                        cleaned_files_count += 1
                                except Exception as fe:
                                    print(f"[Cleanup Worker] 清理孤儿文件 {filename} 失败: {fe}")
                                    
                # D. 自动关闭连接会话以防 SQLite 文件句柄占用
                try:
                    db.Session.remove()
                except Exception:
                    pass
            except Exception as orphan_err:
                print(f"[Cleanup Worker] 尝试进行数据库比对并清除孤儿垃圾失败: {orphan_err}")
                            
            if cleaned_files_count > 0:
                print(f"[Cleanup Worker] 周期清理结束，共计释放并删除 {cleaned_files_count} 个过期临时及孤儿文件。")
        except Exception as e:
            print(f"[Cleanup Worker] 定时回收任务发生异常: {e}")

    def cleanup_task():
        print(f"[Cleanup Worker] 定时清理守护线程启动。检查间隔: {interval}秒, 最大存活时限: {max_age}秒")
        # 启动时执行一次
        do_cleanup()
        # 用 Event.wait 代替 while True + sleep，支持进程重载或关闭时秒级优雅响应退出
        while not _cleanup_stop_event.wait(interval):
            do_cleanup()
        print("[Cleanup Worker] 清理线程优雅退场接收事件，成功终止。")

    _cleanup_stop_event.clear()
    _cleanup_thread = threading.Thread(target=cleanup_task, daemon=True, name="StorageCleanupWorker")
    _cleanup_thread.start()

def stop_cleanup_worker() -> None:
    """发出全局退出信号，优雅终止垃圾清理后台线程"""
    global _cleanup_thread
    print("[Cleanup Worker] 正在发送终止信号给 StorageCleanupWorker 守护线程...")
    _cleanup_stop_event.set()
