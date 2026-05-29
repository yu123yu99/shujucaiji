import os
import shutil
import hashlib
from src.storage.base import BaseStorageAdapter
from src.config.config_manager import ConfigManager

class LocalStorageAdapter(BaseStorageAdapter):
    """
    本地存储适配器实现。
    使用双重暂存-事务提交机制（.tmp 写入 + fsync + os.replace 原子移动）确保断电级文件写入安全。
    """
    
    def __init__(self, config_manager: ConfigManager):
        self.config = config_manager
        # 本地存储根目录，默认设为当前工作目录
        self.root_dir = os.path.abspath(os.getcwd())
        
    def _resolve_path(self, remote_path: str) -> str:
        """解析相对路径为本地绝对路径，防路径穿越安全漏洞"""
        # 如果已经是绝对路径，且在 root_dir 或工作目录下，则直接规范化
        if os.path.isabs(remote_path):
            abs_path = os.path.abspath(remote_path)
        else:
            abs_path = os.path.abspath(os.path.join(self.root_dir, remote_path))
            
        # 安全校验，防止通过 .. 越界访问外部文件
        if not abs_path.startswith(self.root_dir):
            # 如果访问的路径在 raw_data_dir 等已知路径里，仍然允许
            allowed_dirs = [
                os.path.abspath(self.config.get("storage.raw_data_dir", "data/raw")),
                os.path.abspath(self.config.get("storage.processed_data_dir", "data/processed")),
                os.path.abspath(self.config.get("storage.model_dir", "data/models")),
                os.path.abspath(self.config.get("storage.export_dir", "data/exports")),
                os.path.abspath(self.config.get("storage.runs_dir", "data/runs")),
                os.path.abspath(self.config.get("storage.temp_yolo_train_dir", "data/temp_yolo_train")),
            ]
            is_allowed = False
            for d in allowed_dirs:
                if abs_path.startswith(d):
                    is_allowed = True
                    break
            if not is_allowed:
                raise ValueError(f"Path traversal detected or access denied for path: {abs_path}")
        return abs_path

    def upload_file(self, local_path: str, remote_path: str) -> str:
        target_path = self._resolve_path(remote_path)
        if os.path.abspath(local_path) == target_path:
            return remote_path
            
        os.makedirs(os.path.dirname(target_path), exist_ok=True)
        tmp_path = target_path + ".tmp"
        
        try:
            # 采用分块流式写入以降低内存占用，保障大文件安全性
            with open(local_path, 'rb') as fsrc:
                fd = os.open(tmp_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, 'O_BINARY', 0))
                try:
                    while True:
                        buf = fsrc.read(1024 * 1024)
                        if not buf:
                            break
                        os.write(fd, buf)
                    os.fsync(fd)  # 强刷磁盘确保落盘
                finally:
                    os.close(fd)
            os.replace(tmp_path, target_path)
        except Exception as e:
            if os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass
            raise e
        return remote_path

    def download_file(self, remote_path: str, local_path: str) -> None:
        source_path = self._resolve_path(remote_path)
        if source_path == os.path.abspath(local_path):
            return
            
        os.makedirs(os.path.dirname(local_path), exist_ok=True)
        tmp_path = local_path + ".tmp"
        try:
            with open(source_path, 'rb') as fsrc:
                fd = os.open(tmp_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, 'O_BINARY', 0))
                try:
                    while True:
                        buf = fsrc.read(1024 * 1024)
                        if not buf:
                            break
                        os.write(fd, buf)
                    os.fsync(fd)
                finally:
                    os.close(fd)
            os.replace(tmp_path, local_path)
        except Exception as e:
            if os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass
            raise e

    def write_file_bytes(self, remote_path: str, content: bytes) -> None:
        target_path = self._resolve_path(remote_path)
        os.makedirs(os.path.dirname(target_path), exist_ok=True)
        tmp_path = target_path + ".tmp"
        
        try:
            fd = os.open(tmp_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, 'O_BINARY', 0))
            try:
                os.write(fd, content)
                os.fsync(fd)
            finally:
                os.close(fd)
                
            # MD5 校验
            m1 = hashlib.md5(content).hexdigest()
            with open(tmp_path, 'rb') as f:
                m2 = hashlib.md5(f.read()).hexdigest()
            if m1 != m2:
                raise IOError(f"MD5 verification failed during atomic write for {remote_path}")
                
            os.replace(tmp_path, target_path)
        except Exception as e:
            if os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass
            raise e

    def read_file_bytes(self, remote_path: str) -> bytes:
        source_path = self._resolve_path(remote_path)
        with open(source_path, 'rb') as f:
            return f.read()

    def get_url(self, remote_path: str) -> str:
        # 本地模式直接返回文件相对路径，由前端或后端通过静态文件目录提供映射
        # 比如前端直接请求 "/static/raw/vid_xxx.mp4"
        return remote_path

    def delete_file(self, remote_path: str) -> None:
        source_path = self._resolve_path(remote_path)
        if os.path.exists(source_path):
            os.remove(source_path)

    def exists(self, remote_path: str) -> bool:
        try:
            source_path = self._resolve_path(remote_path)
            return os.path.exists(source_path)
        except Exception:
            return False
