from abc import ABC, abstractmethod

class BaseStorageAdapter(ABC):
    """
    持久化存储适配器策略基类。
    提供统一的文件上传、下载、读写、存在性判断、删除等接口，实现计算与存储物理拓扑解耦。
    """
    
    @abstractmethod
    def upload_file(self, local_path: str, remote_path: str) -> str:
        """上传本地文件到存储，返回访问路径或URL"""
        pass
        
    @abstractmethod
    def download_file(self, remote_path: str, local_path: str) -> None:
        """下载存储中的文件到本地指定路径"""
        pass
        
    @abstractmethod
    def write_file_bytes(self, remote_path: str, content: bytes) -> None:
        """向存储中写入字节数据，本地模式下执行原子防污染物理写盘"""
        pass
        
    @abstractmethod
    def read_file_bytes(self, remote_path: str) -> bytes:
        """从存储中读取字节数据"""
        pass
        
    @abstractmethod
    def get_url(self, remote_path: str) -> str:
        """获取文件的访问URL（对于 S3 可是预签名URL，对于 Local 则是静态文件路由路径）"""
        pass
        
    @abstractmethod
    def delete_file(self, remote_path: str) -> None:
        """在存储中物理删除对应文件"""
        pass
        
    @abstractmethod
    def exists(self, remote_path: str) -> bool:
        """校验存储中是否存在指定文件"""
        pass
