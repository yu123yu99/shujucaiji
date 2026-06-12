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

    def run_all(self) -> dict:
        """运行完整的一键物理自愈并回收系统垃圾资源"""
        preview_results = self.heal_preview_cache()
        lock_results = self.heal_zombie_locks()
        test_results = self.heal_test_residues()

        return {
            "preview_cache": preview_results,
            "zombie_locks": lock_results,
            "test_residues": test_results,
            "status": "SUCCESS" if "ERROR" not in lock_results["status"] else "PARTIAL_ERROR"
        }
