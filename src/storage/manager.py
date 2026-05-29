from src.config.config_manager import ConfigManager
from src.storage.local import LocalStorageAdapter
from src.storage.s3 import S3StorageAdapter

class StorageManager:
    """
    存储适配器管理器工厂。
    读取 storage.type 配置项，动态实例化对应的持久化存储策略。
    """
    _instance = None
    _adapter = None
    
    def __new__(cls, *args, **kwargs):
        if not cls._instance:
            cls._instance = super(StorageManager, cls).__new__(cls)
        return cls._instance
        
    def __init__(self, config_manager: ConfigManager = None):
        if self._adapter is not None:
            return
        if config_manager is None:
            config_manager = ConfigManager()
        self.config = config_manager
        
        storage_type = self.config.get("storage.type", "local").lower()
        if storage_type == "s3":
            try:
                self._adapter = S3StorageAdapter(self.config)
            except Exception as e:
                print(f"Warning: Failed to initialize S3StorageAdapter ({e}). Falling back to LocalStorageAdapter.")
                self._adapter = LocalStorageAdapter(self.config)
        else:
            self._adapter = LocalStorageAdapter(self.config)
            
    def get_adapter(self):
        """获取当前的存储适配器策略实例"""
        return self._adapter
