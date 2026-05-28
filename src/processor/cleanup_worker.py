import os
import time
import threading
from src.config.config_manager import ConfigManager

def start_cleanup_worker(config: ConfigManager) -> None:
    """
    启动全局后台垃圾文件定时清理器。
    通过读取全局配置，定期清理 data/processed/ 下的 proc_ 预览图以及 data/exports/ 下导出的临时 ZIP 压缩包，
    从源头上防御磁盘空间爆满引起的服务崩溃。
    """
    # 动态读取配置
    enabled = config.get("storage.cleanup.enabled", True)
    if not enabled:
        print("[Cleanup Worker] 定时垃圾回收清理机制已被显式禁用。")
        return

    interval = int(config.get("storage.cleanup.interval_seconds", 3600))
    max_age = int(config.get("storage.cleanup.file_max_age_seconds", 7200))
    
    processed_dir = os.path.abspath(config.get("storage.processed_data_dir", "data/processed"))
    export_dir = os.path.abspath(config.get("storage.export_dir", "data/exports"))

    def cleanup_task():
        print(f"[Cleanup Worker] 定时清理守护线程启动。检查间隔: {interval}秒, 最大存活时限: {max_age}秒")
        while True:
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
                                # 创建时间或修改时间超过阈值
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
                                
                if cleaned_files_count > 0:
                    print(f"[Cleanup Worker] 周期清理结束，共计释放并删除 {cleaned_files_count} 个过期临时文件。")
            except Exception as e:
                print(f"[Cleanup Worker] 定时回收任务发生异常: {e}")
                
            time.sleep(interval)

    # 启动后台守护线程
    t = threading.Thread(target=cleanup_task, daemon=True, name="StorageCleanupWorker")
    t.start()
