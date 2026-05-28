import os
import sys
from typing import Optional

class CrossPlatformFileLock:
    """
    基于 Python 标准库实现的跨平台非阻塞文件级排他锁。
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
        
        temp_handle = None
        try:
            # 以写模式打开文件（如文件不存在会自动创建）
            temp_handle = open(self.lock_file_path, 'w')
            
            if sys.platform == 'win32':
                import msvcrt
                try:
                    # Windows 下使用 msvcrt.locking 进行文件范围锁定
                    # LK_NBLCK (2) 表示非阻塞锁定，锁定失败会抛出 IOError/OSError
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
                    # LOCK_EX: 排他锁, LOCK_NB: 非阻塞模式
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

    def release(self) -> None:
        """
        主动释放排他锁，并关闭释放文件句柄。
        """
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
