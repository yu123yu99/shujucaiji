import os
import sys
import time
import json
import threading
from typing import Optional
from src.config.config_manager import ConfigManager

class CrossPlatformFileLock:
    """
    基于 Python 标准库实现的跨平台非阻塞文件级排他锁，新增心跳租约与死锁自愈机制。
    用于在多进程（如 Uvicorn 多 workers 部署）或多线程环境下实现全局物理互斥。
    防止由于并发请求导致多进程同时拉起 PyTorch 模型微调或伪标注推理，防范显存溢出 (OOM) 及数据覆写冲突。
    符合 SOLID 原则的单一职责（SRP）与接口隔离原则。
    """

    def __init__(self, lock_file_path: str):
        """
        Args:
            lock_file_path (str): 物理锁文件的路径，例如: "data/locks/finetune.lock"
        """
        self.lock_file_path = lock_file_path
        self.handle: Optional[open] = None
        self._stop_event = threading.Event()
        self._heartbeat_thread: Optional[threading.Thread] = None

    def _write_lease_info(self, handle) -> None:
        """往锁定文件中安全写入当前租约心跳信息"""
        try:
            handle.seek(0)
            lease_data = {
                "timestamp": time.time(),
                "pid": os.getpid(),
                "holder": "CrossPlatformFileLock"
            }
            # 清除原有内容并写回
            json_str = json.dumps(lease_data, indent=2)
            handle.write(json_str)
            handle.flush()
            handle.truncate()
        except Exception:
            pass

    def _heartbeat_worker(self, handle) -> None:
        """后台租约心跳定时刷新守护工作线程"""
        while not self._stop_event.wait(5.0):  # 每5秒刷新一次租约心跳
            if self.handle is None:
                break
            self._write_lease_info(handle)

    def _attempt_self_healing(self) -> bool:
        """
        读取现有锁文件的租约时间戳与PID。
        若超出10分钟无心跳，且占有进程已僵死，则执行自愈强杀该死锁进程以释放物理锁。
        """
        if not os.path.exists(self.lock_file_path):
            return False

        try:
            # 尝试以只读模式读取
            with open(self.lock_file_path, "r", encoding="utf-8") as f:
                data = json.load(f)
                timestamp = float(data.get("timestamp", 0.0))
                pid = int(data.get("pid", 0))
        except Exception:
            # 若文件损坏、为空或因排他锁锁定导致读取PermissionError，降级为物理修改时间判定 (5秒超时即判定为无主残留)
            try:
                mtime = os.path.getmtime(self.lock_file_path)
                if time.time() - mtime > 5.0:
                    print(f"[Lock Self-Healing Warning] Stale/Locked file {self.lock_file_path} detected via mtime. Trying forced removal...")
                    if os.path.exists(self.lock_file_path):
                        os.remove(self.lock_file_path)
                        print(f"[Lock Self-Healing] Successfully forced removed stale lock file {self.lock_file_path} via mtime.")
                        return True
            except Exception as mtime_err:
                print(f"[Lock Self-Healing Error] Failed to heal lock file via mtime: {mtime_err}")
            return False

        now = time.time()
        # 自适应读取配置中的锁超时门限
        config_mgr = ConfigManager()
        lease_timeout = float(config_mgr.get("database.lock_timeout_seconds", 900.0))

        # 判定最后心跳是否彻底超时
        if now - timestamp > lease_timeout:
            print(f"[Lock Self-Healing] Found orphaned lock file: {self.lock_file_path}. Lease expired by {now - timestamp:.1f}s.")
            process_alive = False
            if pid > 0:
                try:
                    # 跨平台进程探针
                    os.kill(pid, 0)
                    process_alive = True
                except OSError:
                    process_alive = False

            if process_alive:
                print(f"[Lock Self-Healing] Orphan lock holder process (PID: {pid}) is still alive but unresponsive. Terminating it to release lock...")
                try:
                    import signal
                    # 发送 SIGTERM 优雅退出
                    os.kill(pid, signal.SIGTERM)
                    time.sleep(1.0)
                    # 判定是否成功终结
                    try:
                        os.kill(pid, 0)
                        # 仍活着，使用 SIGKILL/9 强力打碎死锁进程
                        os.kill(pid, signal.SIGKILL if sys.platform != 'win32' else 9)
                        print(f"[Lock Self-Healing] Forcefully killed process PID {pid}.")
                    except OSError:
                        print(f"[Lock Self-Healing] Process PID {pid} exited gracefully.")
                except Exception as err:
                    print(f"[Lock Self-Healing] Warning: Failed to terminate process PID {pid}: {err}")
            else:
                print(f"[Lock Self-Healing] Holder process (PID: {pid}) is already dead. Cleaning orphaned file...")

            # 尝试物理强行删掉超期死锁物理文件
            try:
                if os.path.exists(self.lock_file_path):
                    os.remove(self.lock_file_path)
                    print(f"[Lock Self-Healing] Successfully cleaned orphaned lock file: {self.lock_file_path}")
                    return True
            except Exception as remove_err:
                print(f"[Lock Self-Healing] Warning: Failed to remove lock file: {remove_err}")
        return False

    def acquire(self) -> bool:
        """
        尝试以非阻塞模式获取排他锁。

        Returns:
            bool: 获取成功返回 True，若已被其他进程/线程占用则立即返回 False。
        """
        if self.handle is not None:
            return False

        # 确保锁文件目录存在
        os.makedirs(os.path.dirname(self.lock_file_path), exist_ok=True)

        def do_lock() -> bool:
            temp_handle = None
            try:
                # 以读写追加模式打开文件以避免冲突
                temp_handle = open(self.lock_file_path, 'r+' if os.path.exists(self.lock_file_path) else 'w+')

                if sys.platform == 'win32':
                    import msvcrt
                    try:
                        # Windows 下使用 msvcrt.locking 进行文件范围锁定
                        temp_handle.seek(0)
                        msvcrt.locking(temp_handle.fileno(), msvcrt.LK_NBLCK, 1)
                        self.handle = temp_handle
                        return True
                    except (IOError, OSError):
                        temp_handle.close()
                        return False
                else:
                    import fcntl
                    try:
                        # Unix/Linux/Mac 下使用 fcntl.flock 进行排他锁定
                        fcntl.flock(temp_handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                        self.handle = temp_handle
                        return True
                    except (IOError, OSError):
                        temp_handle.close()
                        return False

            except Exception as e:
                print(f"Warning: Unexpected error during file lock acquisition: {e}")
                if temp_handle:
                    try:
                        temp_handle.close()
                    except Exception:
                        pass
                return False

        # 1. 尝试第一次锁定
        locked = do_lock()

        # 2. 如果锁定失败，尝试执行心跳租约自愈
        if not locked:
            if self._attempt_self_healing():
                # 自愈清除成功，重试第二次锁定
                locked = do_lock()

        # 3. 锁定成功，启动后台租约刷新线程
        if locked and self.handle is not None:
            self._write_lease_info(self.handle)
            self._stop_event.clear()
            self._heartbeat_thread = threading.Thread(
                target=self._heartbeat_worker,
                args=(self.handle,),
                daemon=True
            )
            self._heartbeat_thread.start()

        return locked

    def release(self) -> None:
        """
        主动释放排他锁，销毁心跳线程，并关闭释放文件句柄。
        """
        # 终止心跳线程
        self._stop_event.set()
        if self._heartbeat_thread and self._heartbeat_thread.is_alive():
            try:
                self._heartbeat_thread.join(timeout=1.0)
            except Exception:
                pass
        self._heartbeat_thread = None

        if self.handle is None:
            return

        try:
            if sys.platform == 'win32':
                import msvcrt
                try:
                    # Windows 下解锁
                    self.handle.seek(0)
                    msvcrt.locking(self.handle.fileno(), msvcrt.LK_UNLCK, 1)
                except Exception:
                    pass
            else:
                import fcntl
                try:
                    # Unix 下解锁
                    fcntl.flock(self.handle.fileno(), fcntl.LOCK_UN)
                except Exception:
                    pass
        finally:
            try:
                self.handle.close()
            except Exception:
                pass
            self.handle = None

            # 尝试删除该锁文件以保持数据目录整洁
            try:
                if os.path.exists(self.lock_file_path):
                    os.remove(self.lock_file_path)
            except Exception:
                pass

    def __enter__(self):
        """支持 with 上下文管理器，提供非阻塞转阻塞的自适应循环等待机制，具有最大超时自愈防护"""
        start_time = time.time()
        while not self.acquire():
            if time.time() - start_time > 5.0:
                print(f"[FileLock WARNING] Obtain file lock {self.lock_file_path} timed out after 5.0s. Force-breaking lock and acquiring...")
                try:
                    if os.path.exists(self.lock_file_path):
                        os.remove(self.lock_file_path)
                except Exception:
                    pass
                # 物理强删后最后尝试获取一次
                if self.acquire():
                    break
                raise RuntimeError(f"Obtaining file lock {self.lock_file_path} timed out. Possible deadlock.")
            time.sleep(0.01)
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        """离开 with 上下文自动安全释放锁"""
        self.release()
