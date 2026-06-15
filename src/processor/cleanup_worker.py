import logging
import os
import shutil
import threading
import time
from typing import Any
from src.config.config_manager import ConfigManager
from src.storage.quarantine import QuarantineManager

# 全局优雅退出控制事件
_cleanup_stop_event = threading.Event()
_cleanup_thread = None
logger = logging.getLogger(__name__)


def _log_cleanup_event(message: object, *args: Any, **kwargs: Any) -> None:
    """Route cleanup diagnostics through the project logger without noisy stdout writes."""
    sep = kwargs.get("sep", " ")
    text = sep.join(str(part) for part in (message, *args))
    if any(token in text for token in ("DANGER", "🚨")):
        logger.error(text)
    elif any(token in text for token in ("WARNING", "失败", "异常", "Failed", "Error")):
        logger.warning(text)
    elif any(token in text for token in ("禁用", "启动", "终止", "正在发送")):
        logger.info(text)
    else:
        logger.info(text)

def do_cleanup(config: ConfigManager, db: Any = None) -> int:
    """
    执行全局垃圾文件与过期目录的物理清理。
    通过读取全局配置，定期清理 data/processed/ 下的 proc_ 预览图、data/exports/ 下导出的临时 ZIP 压缩包，
    以及 data/runs/ 下残留的过期异步状态缓存 JSON 文件和训练临时目录。
    同时，扫描并清洗数据库中未登记的游离孤儿媒体文件。
    返回被清理的文件或目录总数。
    """
    from src.config.file_lock import CrossPlatformFileLock
    # 全局清理锁文件，防止多节点并发垃圾清理引发物理读写冲突
    raw_data_dir = config.get("storage.raw_data_dir", "data/raw")
    cleanup_lock_path = os.path.abspath(os.path.join(raw_data_dir, "../locks/cleanup_worker.lock"))
    lock = CrossPlatformFileLock(cleanup_lock_path)
    
    if not lock.acquire():
        logger.info("[Cleanup Worker] 已有其他节点或线程正在执行垃圾清理，本次任务主动避让。")
        return 0

    try:
        return _execute_cleanup_transaction(config, db, lock)
    finally:
        lock.release()


def _execute_cleanup_transaction(config: ConfigManager, db: Any, lock: Any) -> int:
    now = time.time()
    cleaned_files_count = 0
    quarantine = QuarantineManager(config)

    processed_dir = os.path.abspath(config.get("storage.processed_data_dir", "data/processed"))
    export_dir = os.path.abspath(config.get("storage.export_dir", "data/exports"))
    runs_dir = os.path.abspath(config.get("storage.runs_dir", "data/runs"))
    temp_upload_dir = os.path.abspath(config.get("storage.temp_upload_dir", "data/temp_uploads"))

    # 动态读取配置
    max_age = int(config.get("storage.cleanup.file_max_age_seconds", 7200))
    preview_max_age = int(config.get("storage.cleanup.preview_max_age_seconds", 900))
    orphan_safe_age = int(config.get("storage.cleanup.orphan_safe_age_seconds", 1800))
    temp_upload_max_age = int(config.get("storage.cleanup.temp_upload_max_age_seconds", 86400))
    
    # 分布式模式保护开关
    distributed_mode = bool(config.get("storage.cleanup.distributed_mode", False))
    if distributed_mode:
        # 在分布式存储挂载模式下，强制对游离文件冷却期延长4倍，防止网络文件同步时间差被误杀
        original_orphan_age = orphan_safe_age
        orphan_safe_age = max(orphan_safe_age * 4, 7200)
        logger.info(
            f"[Cleanup Worker SafeGuard] ⚠️ 当前处于分布式存储集群挂载模式下运行。"
            f"已强制启用传输保护时限：游离文件冷却安全期从 {original_orphan_age}s 延长至 {orphan_safe_age}s！"
        )

    # 物理引入宿主机磁盘高水位自适应保护降载机制，杜绝爆满崩溃
    # 保存原始配置值以进行 min 限制，确保自适应清理绝不增大过期时间
    orig_max_age = max_age
    orig_preview_max_age = preview_max_age
    orig_orphan_safe_age = orphan_safe_age
    orig_temp_upload_max_age = temp_upload_max_age

    import shutil
    disk_path = processed_dir if os.path.exists(processed_dir) else "."
    try:
        total, used, free = shutil.disk_usage(disk_path)
        disk_usage_ratio = used / total
        if disk_usage_ratio > 0.90:
            # 磁盘空间极度危急（超过90%），强制时限物理收缩至 10% 以进行超强冲刷
            max_age = min(orig_max_age, max(60, int(orig_max_age * 0.1)))
            preview_max_age = min(orig_preview_max_age, max(30, int(orig_preview_max_age * 0.1)))
            orphan_safe_age = min(orig_orphan_safe_age, max(60, int(orig_orphan_safe_age * 0.1)))
            temp_upload_max_age = min(orig_temp_upload_max_age, max(300, int(orig_temp_upload_max_age * 0.1)))
            _log_cleanup_event(f"[Cleanup Worker SafeGuard] 🚨 DANGER: 宿主机磁盘空间利用率高达 {disk_usage_ratio * 100:.1f}%！已强制启用极速 10x 回收策略！")
        elif disk_usage_ratio > 0.80:
            # 磁盘空间处于偏高状态（超过80%），强制时限物理收缩至 50%（预览图收缩至 30%）以加速空间回收
            max_age = min(orig_max_age, max(120, int(orig_max_age * 0.5)))
            preview_max_age = min(orig_preview_max_age, max(60, int(orig_preview_max_age * 0.3)))
            orphan_safe_age = min(orig_orphan_safe_age, max(120, int(orig_orphan_safe_age * 0.5)))
            temp_upload_max_age = min(orig_temp_upload_max_age, max(600, int(orig_temp_upload_max_age * 0.5)))
            _log_cleanup_event(f"[Cleanup Worker SafeGuard] ⚠️ WARNING: 宿主机磁盘空间已触及高水位限值 ({disk_usage_ratio * 100:.1f}%)！已自适应激活 2x 清理加速策略以释放存储空间！")
    except Exception as e:
        _log_cleanup_event(f"[Cleanup Worker SafeGuard] 获取宿主机磁盘容量指标失败: {e}")

    # 1. 扫描并清理 data/exports/ 下的过期 zip 数据集包
    if os.path.exists(export_dir):
        for filename in os.listdir(export_dir):
            if filename.endswith(".zip"):
                file_path = os.path.join(export_dir, filename)
                try:
                    stat = os.stat(file_path)
                    if now - stat.st_mtime > max_age:
                        quarantine.quarantine(file_path, reason="expired_export")
                        _log_cleanup_event(f"[Cleanup Worker] 清理过期数据集导出包: {filename}")
                        cleaned_files_count += 1
                except Exception as fe:
                    _log_cleanup_event(f"[Cleanup Worker] 尝试清理文件 {filename} 失败: {fe}")

    # 2. 扫描并清理 data/processed/ 下过期预览图片/视频 (仅清理含有 proc_ 前缀的衍生文件，防止误删用户重要资产)
    if os.path.exists(processed_dir):
        for filename in os.listdir(processed_dir):
            if filename.startswith("proc_"):
                file_path = os.path.join(processed_dir, filename)
                try:
                    stat = os.stat(file_path)
                    if now - stat.st_mtime > preview_max_age:
                        quarantine.quarantine(file_path, reason="expired_preview")
                        _log_cleanup_event(f"[Cleanup Worker] 清理过期中间处理文件: {filename}")
                        cleaned_files_count += 1
                except Exception as fe:
                    _log_cleanup_event(f"[Cleanup Worker] 尝试清理文件 {filename} 失败: {fe}")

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
                            quarantine.quarantine(item_path, reason="expired_video_status")
                            _log_cleanup_event(f"[Cleanup Worker] 清理过期视频状态 JSON 缓存: {item}")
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
                                quarantine.quarantine(sub_path, reason="expired_training_run")
                                _log_cleanup_event(f"[Cleanup Worker] 清理过期 YOLO/微调 临时运行任务目录: {item}/{sub_item}")
                                cleaned_files_count += 1
            except Exception as fe:
                _log_cleanup_event(f"[Cleanup Worker] 尝试清理 runs 中的项 {item} 失败: {fe}")

    # 4. 扫描清算并强制回收 data/raw/ 与 data/processed/ 中的游离“孤儿”媒体垃圾 (Orphan Files)
    db_to_use = db
    local_db_created = False
    try:
        if db_to_use is None:
            from src.db.db_manager import DBManager
            db_to_use = DBManager(config)
            local_db_created = True
        db_paths = set()

        # A. 读取数据库登记簿中全部图片资产路径
        all_imgs = db_to_use.get_all_images()
        for img in all_imgs:
            p = img.get("local_path")
            if p:
                db_paths.add(os.path.abspath(p))

        # B. 读取数据库登记簿中全部视频资产路径
        from sqlalchemy import text
        with db_to_use.engine.connect() as conn:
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
                                quarantine.quarantine(abs_file_path, reason="unregistered_raw_orphan")
                                _log_cleanup_event(f"[Cleanup Worker] 成功物理清理未登记游离孤儿文件 (已超过安全期): {filename}")
                                cleaned_files_count += 1
                        except Exception as fe:
                            _log_cleanup_event(f"[Cleanup Worker] 清理孤儿文件 {filename} 失败: {fe}")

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
                                    quarantine.quarantine(abs_file_path, reason="unregistered_processed_orphan")
                                    _log_cleanup_event(f"[Cleanup Worker] 成功物理清理处理目录下未登记游离孤儿文件 (已超过安全期): {filename}")
                                    cleaned_files_count += 1
                            except Exception as fe:
                                _log_cleanup_event(f"[Cleanup Worker] 清理处理目录下孤儿文件 {filename} 失败: {fe}")
    except Exception as orphan_err:
        _log_cleanup_event(f"[Cleanup Worker] 尝试进行数据库比对并清除孤儿垃圾失败: {orphan_err}")
    finally:
        if local_db_created and db_to_use is not None:
            try:
                db_to_use.Session.remove()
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
                                _log_cleanup_event(f"[Cleanup Worker] 清理崩溃残留的无主物理锁文件: {filename}")
                                cleaned_files_count += 1
                        except Exception as lock_del_err:
                            _log_cleanup_event(f"[Cleanup Worker] 清理锁文件 {filename} 失败: {lock_del_err}")
    except Exception as lock_cleanup_err:
        _log_cleanup_event(f"[Cleanup Worker] 尝试清洗崩溃物理锁文件目录时发生异常: {lock_cleanup_err}")

    # 6. 扫描并物理强删 data/temp_uploads/ 下创建/修改时间及内部所有文件最晚修改时间超过限时的孤儿分片目录
    if os.path.exists(temp_upload_dir):
        import shutil
        for item in os.listdir(temp_upload_dir):
            item_path = os.path.join(temp_upload_dir, item)
            if os.path.isdir(item_path):
                try:
                    # 遍历该分片上传目录内所有子文件的最晚修改时间
                    # 在 Windows 系统下，目录的修改时间容易被系统强制重设，因而优先以内部物理文件的修改时间为判定依据
                    file_mtimes = []
                    for root, dirs, files in os.walk(item_path):
                        for f in files:
                            f_path = os.path.join(root, f)
                            try:
                                file_mtimes.append(os.path.getmtime(f_path))
                            except Exception:
                                pass

                    max_mtime = max(file_mtimes) if file_mtimes else os.path.getmtime(item_path)

                    if now - max_mtime > temp_upload_max_age:
                        quarantine.quarantine(item_path, reason="expired_upload_session")
                        _log_cleanup_event(f"[Cleanup Worker] 清理过期断点续传临时分片目录: {item}")
                        cleaned_files_count += 1
                except Exception as fe:
                    _log_cleanup_event(f"[Cleanup Worker] 尝试清理临时分片目录 {item} 失败: {fe}")

    # 7. 扫描并自动物理剔除过期的不活跃 Worker 状态，便于多机扩展集群自愈
    try:
        import datetime
        timeout = float(config.get("celery.heartbeat_timeout", 30.0))
        raw_workers = db_to_use.get_all_celery_workers()
        now_dt = datetime.datetime.utcnow()
        for w in raw_workers:
            updated_at = w["updated_at"]
            elapsed = (now_dt - updated_at).total_seconds()
            if w["status"] == "offline" or elapsed > timeout:
                db_to_use.delete_system_status(f"celery_worker_status:{w['name']}")
                _log_cleanup_event(f"[Cleanup Worker] 自动物理剔除过期离线 Celery Worker 状态: {w['name']}")
                cleaned_files_count += 1
    except Exception as worker_cleanup_err:
        _log_cleanup_event(f"[Cleanup Worker] 自动物理清理过期 Worker 状态失败: {worker_cleanup_err}")

    # 8. 物理清洗 tests/ 下遗留的测试 DB、以 test_ 开头的临时库及 temp_test_cleanup 残留目录
    try:
        tests_dir = config.get("storage.cleanup.developer_artifacts.tests_dir") if config.get("storage.cleanup.developer_artifacts.enabled") else None
        test_file_cooldown = float(config.get("storage.cleanup.developer_artifacts.test_file_cooldown_seconds") or 0)
        test_dir_cooldown = float(config.get("storage.cleanup.developer_artifacts.test_dir_cooldown_seconds") or 0)
        if tests_dir and os.path.exists(tests_dir):
            for filename in os.listdir(tests_dir):
                item_path = os.path.join(tests_dir, filename)
                if os.path.isfile(item_path) and _matches_developer_test_file(config, filename):
                    stat = os.stat(item_path)
                    # 保障冷却期，安全删除残留测试库
                    if now - stat.st_mtime > test_file_cooldown:
                        os.remove(item_path)
                        _log_cleanup_event(f"[Cleanup Worker] 物理清除测试残留文件: {item_path}")
                        cleaned_files_count += 1
                elif os.path.isdir(item_path) and _matches_developer_test_dir(config, filename):
                    try:
                        stat = os.stat(item_path)
                        # 保障安全冷却期，不误杀当前正在运行的测试临时目录
                        if now - stat.st_mtime > test_dir_cooldown:
                            shutil.rmtree(item_path)
                            _log_cleanup_event(f"[Cleanup Worker] 物理清除测试残留目录: {item_path}")
                            cleaned_files_count += 1
                    except Exception as dir_err:
                        _log_cleanup_event(f"[Cleanup Worker] 获取测试残留目录 {item_path} 状态失败: {dir_err}")
    except Exception as tests_err:
        _log_cleanup_event(f"[Cleanup Worker] 清洗 tests 残留失败: {tests_err}")

    # 9. 物理清理 data/test_runs 和 data/test_runs_lock 目录
    for test_dir_name in (config.get("storage.cleanup.developer_artifacts.test_run_dirs") or []) if config.get("storage.cleanup.developer_artifacts.enabled") else []:
        try:
            if os.path.exists(test_dir_name):
                shutil.rmtree(test_dir_name)
                _log_cleanup_event(f"[Cleanup Worker] 物理清除测试运行残留数据库目录: {test_dir_name}")
                cleaned_files_count += 1
        except Exception as tr_err:
            _log_cleanup_event(f"[Cleanup Worker] 清除 {test_dir_name} 失败: {tr_err}")

    # 10. 清洗 data/reports/ 目录下累积的过期体检与压测报告 (仅保留最新3份报告，其余超期全部物理抹除)
    try:
        reports_dir = config.get("storage.reports_dir")
        if reports_dir and os.path.exists(reports_dir):
            report_files = []
            for filename in os.listdir(reports_dir):
                if filename.endswith(".md") or filename.endswith(".html"):
                    file_path = os.path.join(reports_dir, filename)
                    report_files.append((file_path, os.path.getmtime(file_path)))

            # 按修改时间从新到旧排序
            report_files.sort(key=lambda x: x[1], reverse=True)
            reports_to_keep = int(config.get("storage.cleanup.reports_to_keep") or 0)
            for old_report_path, _ in report_files[reports_to_keep:]:
                try:
                    quarantine.quarantine(old_report_path, reason="expired_report")
                    _log_cleanup_event(f"[Cleanup Worker] 清理历史过期巡检报告: {os.path.basename(old_report_path)}")
                    cleaned_files_count += 1
                except Exception as del_rep_err:
                    _log_cleanup_event(f"[Cleanup Worker] 删除过期巡检报告 {old_report_path} 失败: {del_rep_err}")
    except Exception as rep_err:
        _log_cleanup_event(f"[Cleanup Worker] 清洗 data/reports/ 失败: {rep_err}")

    # 11. 清洗 data/temp_yolo_train 残留临时文件
    try:
        temp_yolo_dir = config.get("storage.temp_yolo_train_dir")
        if temp_yolo_dir and os.path.exists(temp_yolo_dir):
            for filename in os.listdir(temp_yolo_dir):
                file_path = os.path.join(temp_yolo_dir, filename)
                try:
                    stat = os.stat(file_path)
                    if now - stat.st_mtime > max_age:
                        quarantine.quarantine(file_path, reason="expired_yolo_temp")
                        _log_cleanup_event(f"[Cleanup Worker] 清理过期 YOLO 训练临时文件/目录: {filename}")
                        cleaned_files_count += 1
                except Exception as del_yolo_err:
                    _log_cleanup_event(f"[Cleanup Worker] 删除 YOLO 训练临时残留 {filename} 失败: {del_yolo_err}")
    except Exception as yolo_err:
        _log_cleanup_event(f"[Cleanup Worker] 清洗 data/temp_yolo_train 失败: {yolo_err}")

    if (
        config.get("storage.cleanup.developer_artifacts.enabled")
        or config.get("storage.cleanup.developer_artifacts.cache_enabled")
    ):
        cleaned_files_count += _cleanup_developer_cache_artifacts(config, now)

    cleaned_files_count += quarantine.purge_expired(now=now)

    # 12. 调用自愈组件执行多人协作僵尸独占锁的强杀与数据库清理
    try:
        from src.checker.healer import SystemAutoHealer
        healer = SystemAutoHealer(config)

        # 12a. 多人协作僵尸锁清理
        healer_results = healer.heal_zombie_locks()
        _log_cleanup_event("[Cleanup Worker] 自动多人协作僵尸锁清理: 成功释放 %s 个过期锁记录。", healer_results.get("healed_count", 0))

        # 12b. 3D BBox 细粒度实体协作锁清理
        entity_lock_results = healer.heal_zombie_entity_locks()
        _log_cleanup_event("[Cleanup Worker] 自动 3D BBox 协作锁清理: 成功释放 %s 个过期锁记录。", entity_lock_results.get("healed_count", 0))

        # 12c. 物理清理过期模型版本大权重
        archive_results = healer.heal_expired_model_archives()
        if archive_results.get("status") == "SUCCESS" and archive_results.get("cleaned_count", 0) > 0:
            _log_cleanup_event("[Cleanup Worker] 定时模型版本清理完成。清理大权重和元数据 %s 项，当前最大保留版本: %s",
                               archive_results.get("cleaned_count", 0), archive_results.get("max_keep_versions", 3))
    except Exception as healer_err:
        _log_cleanup_event("[Cleanup Worker] 执行 SystemAutoHealer 自愈任务失败: %s", healer_err)

    if cleaned_files_count:
        logger.info("Storage cleanup completed; cleaned %s artifact(s).", cleaned_files_count)
    else:
        logger.debug("Storage cleanup completed; no artifacts removed.")

    return cleaned_files_count


def _matches_developer_test_file(config: ConfigManager, filename: str) -> bool:
    protected_extensions = config.get("storage.cleanup.developer_artifacts.protected_file_extensions") or []
    if any(filename.endswith(ext) for ext in protected_extensions):
        return False

    extensions = config.get("storage.cleanup.developer_artifacts.test_file_extensions") or []
    prefixes = config.get("storage.cleanup.developer_artifacts.test_file_prefixes") or []
    markers = config.get("storage.cleanup.developer_artifacts.test_file_name_markers") or []
    return (
        any(filename.endswith(ext) for ext in extensions)
        or any(filename.startswith(prefix) for prefix in prefixes)
        or any(marker in filename for marker in markers)
    )


def _matches_developer_test_dir(config: ConfigManager, dirname: str) -> bool:
    markers = config.get("storage.cleanup.developer_artifacts.test_dir_name_markers") or []
    return any(marker in dirname for marker in markers)


def _cleanup_developer_cache_artifacts(config: ConfigManager, now: float) -> int:
    cleaned_count = 0
    cooldown = float(config.get("storage.cleanup.developer_artifacts.cache_cooldown_seconds") or 0)
    last_cache_cleanup_time = getattr(do_cleanup, "_last_cache_cleanup_time", 0)
    if now - last_cache_cleanup_time <= cooldown:
        return cleaned_count

    do_cleanup._last_cache_cleanup_time = now
    cache_root = config.get("storage.cleanup.developer_artifacts.cache_root")
    cache_dir_names = set(config.get("storage.cleanup.developer_artifacts.cache_dir_names") or [])
    exclude_markers = config.get("storage.cleanup.developer_artifacts.cache_exclude_markers") or []
    if not cache_root or not cache_dir_names:
        return cleaned_count

    try:
        for root, dirs, _files in os.walk(cache_root, topdown=True):
            if any(marker in root for marker in exclude_markers):
                continue
            for dirname in list(dirs):
                if dirname not in cache_dir_names:
                    continue
                dir_path = os.path.join(root, dirname)
                try:
                    shutil.rmtree(dir_path)
                    _log_cleanup_event(f"[Cleanup Worker] 物理清除编译缓存目录: {dir_path}")
                    cleaned_count += 1
                    dirs.remove(dirname)
                except Exception as cache_del_err:
                    _log_cleanup_event(f"[Cleanup Worker] 删除编译缓存 {dir_path} 失败: {cache_del_err}")
    except Exception as cache_err:
        _log_cleanup_event(f"[Cleanup Worker] 递归清扫编译缓存失败: {cache_err}")

    return cleaned_count

def start_cleanup_worker(config: ConfigManager, db: Any = None) -> None:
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
        _log_cleanup_event("[Cleanup Worker] 定时垃圾回收清理机制已被显式禁用。")
        return

    interval = int(config.get("storage.cleanup.interval_seconds", 3600))

    def cleanup_task():
        _log_cleanup_event(f"[Cleanup Worker] 定时清理守护线程启动。为保障主服务冷启动极速响应并杜绝 SQLite 并发锁竞争，延迟 5.0 秒后首次执行。检查间隔: {interval}秒")
        # 延迟 5.0 秒执行，完美避开主进程启动的繁忙期
        time.sleep(5.0)
        try:
            do_cleanup(config, db)
        except Exception as e:
            _log_cleanup_event(f"[Cleanup Worker] 定时清理单步执行异常: {e}")

        # 用 Event.wait 代替 while True + sleep，支持进程重载或关闭时秒级优雅响应退出
        while not _cleanup_stop_event.wait(interval):
            try:
                do_cleanup(config, db)
            except Exception as e:
                _log_cleanup_event(f"[Cleanup Worker] 定时清理单步执行异常: {e}")
        _log_cleanup_event("[Cleanup Worker] 清理线程优雅退场接收事件，成功终止。")

    _cleanup_stop_event.clear()
    _cleanup_thread = threading.Thread(target=cleanup_task, daemon=True, name="StorageCleanupWorker")
    _cleanup_thread.start()

def stop_cleanup_worker() -> None:
    """发出全局退出信号，优雅终止垃圾清理后台线程"""
    global _cleanup_thread
    _log_cleanup_event("[Cleanup Worker] 正在发送终止信号给 StorageCleanupWorker 守护线程...")
    _cleanup_stop_event.set()
