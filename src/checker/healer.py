import os
import glob
import time
import datetime
from src.config.config_manager import ConfigManager
from src.db.db_manager import DBManager

class SystemAutoHealer:
    """
    一键物理自愈与超期资源回收模块。
    负责执行以下高内聚自愈任务：
    1. 清理 storage.processed_data_dir 中超期的 proc_* 临时预览缓存图（超时时间源自 config.yaml 中的 preview_max_age_seconds）。
    2. 回收数据库中所有已过期的多人协作僵尸独占锁（超时时间源自 config.yaml 中的 lock_timeout_seconds）。
    """

    def __init__(self, config_manager: ConfigManager):
        self.config = config_manager
        self.db = DBManager(config_manager)

    def heal_preview_cache(self) -> dict:
        """物理清除超期衍生预览缓存图片与视频文件"""
        processed_dir = os.path.abspath(self.config.get("storage.processed_data_dir", "data/processed"))
        preview_max_age = int(self.config.get("storage.cleanup.preview_max_age_seconds", 900))

        cleaned_count = 0
        failed_count = 0
        now = time.time()

        if os.path.exists(processed_dir):
            pattern = os.path.join(processed_dir, "proc_*")
            for file_path in glob.glob(pattern):
                try:
                    if os.path.isfile(file_path):
                        stat = os.stat(file_path)
                        # 判断文件最后修改时间是否超过指定存活时限
                        if now - stat.st_mtime > preview_max_age:
                            os.remove(file_path)
                            cleaned_count += 1
                except Exception as e:
                    print(f"Failed to remove stale preview {file_path}: {e}")
                    failed_count += 1

        return {
            "cleaned_count": cleaned_count,
            "failed_count": failed_count,
            "max_age_seconds": preview_max_age,
            "directory": processed_dir
        }

    def heal_zombie_locks(self) -> dict:
        """强杀并释放数据库中超期的协作标注僵尸锁"""
        from src.db.models import ImageModel
        lock_timeout = float(self.config.get("database.lock_timeout_seconds", 900.0))

        healed_count = 0
        try:
            with self.db.session_scope() as session:
                now = datetime.datetime.utcnow()
                cutoff_time = now - datetime.timedelta(seconds=lock_timeout)

                # 寻找已经加锁，且加锁时间超过 cutoff_time 的所有图片对象
                zombie_images = session.query(ImageModel).filter(
                    ImageModel.locked_by.isnot(None),
                    ImageModel.locked_at < cutoff_time
                ).all()

                healed_count = len(zombie_images)
                for img in zombie_images:
                    img.locked_by = None
                    img.locked_at = None

            return {
                "healed_count": healed_count,
                "lock_timeout_seconds": lock_timeout,
                "status": "SUCCESS"
            }
        except Exception as e:
            return {
                "healed_count": 0,
                "lock_timeout_seconds": lock_timeout,
                "status": f"ERROR: {str(e)}"
            }

    def heal_test_residues(self) -> dict:
        """物理清除在 data/ 目录下由于测试套件运行遗留的所有 test_* 临时测试目录与垃圾文件"""
        import shutil
        data_dir = os.path.abspath(self.config.get("storage.data_dir", "data"))
        cleaned_dirs = []
        failed_count = 0

        if os.path.exists(data_dir):
            for item in os.listdir(data_dir):
                item_path = os.path.join(data_dir, item)
                # 检查目录名以 test_ 开头或以 _test 结尾的测试目录
                if os.path.isdir(item_path) and (item.startswith("test_") or item.endswith("_test")):
                    try:
                        import stat
                        def remove_readonly(func, path, _):
                            os.chmod(path, stat.S_IWRITE)
                            func(path)
                        shutil.rmtree(item_path, onerror=remove_readonly)
                        cleaned_dirs.append(item)
                    except Exception as e:
                        print(f"Failed to remove stale test directory {item_path}: {e}")
                        failed_count += 1

        return {
            "cleaned_dirs": cleaned_dirs,
            "failed_count": failed_count,
            "directory": data_dir
        }

    def heal_developer_artifacts(self) -> dict:
        """根据配置物理清理 __pycache__、.pytest_cache 等开发期产生的编译及测试缓存文件夹，以及无用日志文件"""
        import shutil
        import stat

        enabled = bool(self.config.get("storage.cleanup.developer_artifacts.enabled", False))
        cache_enabled = bool(self.config.get("storage.cleanup.developer_artifacts.cache_enabled", False))

        cleaned_dirs = []
        cleaned_files = []
        failed_count = 0

        if not (enabled and cache_enabled):
            return {
                "cleaned_dirs": [],
                "cleaned_files": [],
                "failed_count": 0,
                "status": "DISABLED"
            }

        cache_root = os.path.abspath(self.config.get("storage.cleanup.developer_artifacts.cache_root", "."))
        cache_dir_names = self.config.get("storage.cleanup.developer_artifacts.cache_dir_names", ["__pycache__", ".pytest_cache"])
        exclude_markers = self.config.get("storage.cleanup.developer_artifacts.cache_exclude_markers", [".git", "venv", "Anaconda"])

        def remove_readonly(func, path, _):
            os.chmod(path, stat.S_IWRITE)
            func(path)

        for root, dirs, files in os.walk(cache_root, topdown=True):
            dirs[:] = [d for d in dirs if d not in exclude_markers]
            for d in list(dirs):
                if d in cache_dir_names:
                    dir_path = os.path.join(root, d)
                    try:
                        shutil.rmtree(dir_path, onerror=remove_readonly)
                        cleaned_dirs.append(os.path.relpath(dir_path, cache_root))
                        dirs.remove(d)
                    except Exception as e:
                        print(f"Failed to remove cache directory {dir_path}: {e}")
                        failed_count += 1

        data_dir = os.path.abspath(self.config.get("storage.data_dir", "data"))
        if os.path.exists(data_dir):
            for file_name in os.listdir(data_dir):
                if file_name.startswith("celery-worker.std") and file_name.endswith(".log"):
                    file_path = os.path.join(data_dir, file_name)
                    try:
                        os.remove(file_path)
                        cleaned_files.append(file_name)
                    except Exception as e:
                        print(f"Failed to remove log file {file_path}: {e}")
                        failed_count += 1

        return {
            "cleaned_dirs": cleaned_dirs,
            "cleaned_files": cleaned_files,
            "failed_count": failed_count,
            "status": "SUCCESS"
        }

    def heal_sqlite_wal(self) -> dict:
        """针对 SQLite 后端，在空闲时主动执行 wal_checkpoint(TRUNCATE) 以收缩 WAL 日志文件体积"""
        db_type = self.config.get("database.db_type", "sqlite")
        if db_type != "sqlite":
            return {"status": "SKIPPED", "message": "Non-SQLite database"}

        try:
            from sqlalchemy import text
            with self.db.session_scope() as session:
                session.execute(text("PRAGMA wal_checkpoint(TRUNCATE);"))
            return {"status": "SUCCESS", "message": "Successfully truncated SQLite WAL file"}
        except Exception as e:
            return {"status": "ERROR", "message": str(e)}
    def heal_zombie_entity_locks(self) -> dict:
        """强杀并释放数据库中超期的细粒度 3D BBox 协作标定锁"""
        from src.db.models import EntityLockModel
        lock_timeout = 35.0

        healed_count = 0
        try:
            with self.db.session_scope() as session:
                now = datetime.datetime.utcnow()
                cutoff_time = now - datetime.timedelta(seconds=lock_timeout)

                zombie_locks = session.query(EntityLockModel).filter(
                    EntityLockModel.locked_at < cutoff_time
                ).all()

                healed_count = len(zombie_locks)
                for lock_record in zombie_locks:
                    session.delete(lock_record)

            return {
                "healed_count": healed_count,
                "lock_timeout_seconds": lock_timeout,
                "status": "SUCCESS"
            }
        except Exception as e:
            return {
                "healed_count": 0,
                "lock_timeout_seconds": lock_timeout,
                "status": f"ERROR: {str(e)}"
            }

    def heal_expired_model_archives(self) -> dict:
        """根据版本控制策略物理清理超期的旧微调模型权重及 ONNX 导出包，防止磁盘撑爆"""
        archive_enabled = bool(self.config.get("training.model_archive.enabled", True))
        max_keep = int(self.config.get("training.model_archive.max_keep_versions", 3))
        archive_dir = os.path.abspath(self.config.get("training.model_archive.archive_dir", "data/models/archive"))

        if not archive_enabled or not os.path.exists(archive_dir):
            return {"status": "DISABLED", "cleaned_count": 0}

        cleaned_count = 0
        deleted_versions = []
        try:
            import json
            import glob
            card_pattern = os.path.join(archive_dir, "model_card_*.json")
            cards = []
            for card_path in glob.glob(card_pattern):
                try:
                    with open(card_path, "r", encoding="utf-8") as f:
                        meta = json.load(f)
                        timestamp = float(meta.get("timestamp", 0.0) or os.path.getmtime(card_path))
                        cards.append({
                            "card_path": card_path,
                            "timestamp": timestamp,
                            "save_path": meta.get("save_path"),
                            "onnx_path": meta.get("onnx_path"),
                            "task_id": meta.get("task_id", "unknown")
                        })
                except Exception:
                    pass

            cards.sort(key=lambda x: x["timestamp"], reverse=True)

            if len(cards) > max_keep:
                expired_cards = cards[max_keep:]
                for card in expired_cards:
                    s_path = card["save_path"]
                    if s_path:
                        abs_s_path = os.path.abspath(s_path)
                        if os.path.exists(abs_s_path):
                            try:
                                os.remove(abs_s_path)
                                cleaned_count += 1
                            except Exception:
                                pass
                    o_path = card["onnx_path"]
                    if o_path:
                        abs_o_path = os.path.abspath(o_path)
                        if os.path.exists(abs_o_path):
                            try:
                                os.remove(abs_o_path)
                                cleaned_count += 1
                            except Exception:
                                pass
                    if os.path.exists(card["card_path"]):
                        try:
                            os.remove(card["card_path"])
                            cleaned_count += 1
                        except Exception:
                            pass
                    deleted_versions.append(card["task_id"])

            return {
                "status": "SUCCESS",
                "cleaned_count": cleaned_count,
                "deleted_versions": deleted_versions,
                "total_versions_found": len(cards),
                "max_keep_versions": max_keep
            }
        except Exception as e:
            return {
                "status": f"ERROR: {str(e)}",
                "cleaned_count": 0,
                "deleted_versions": []
            }

    def run_all(self) -> dict:
        """运行完整的一键物理自愈并回收系统垃圾资源"""
        preview_results = self.heal_preview_cache()
        lock_results = self.heal_zombie_locks()
        entity_lock_results = self.heal_zombie_entity_locks()
        model_archive_results = self.heal_expired_model_archives()
        test_results = self.heal_test_residues()
        artifact_results = self.heal_developer_artifacts()
        wal_results = self.heal_sqlite_wal()

        status_success = (
            "ERROR" not in lock_results["status"]
            and "ERROR" not in entity_lock_results["status"]
            and "ERROR" not in model_archive_results["status"]
            and "ERROR" not in wal_results["status"]
        )

        return {
            "preview_cache": preview_results,
            "zombie_locks": lock_results,
            "zombie_entity_locks": entity_lock_results,
            "model_archives": model_archive_results,
            "test_residues": test_results,
            "developer_artifacts": artifact_results,
            "sqlite_wal": wal_results,
            "status": "SUCCESS" if status_success else "PARTIAL_ERROR"
        }
