import os
import yaml
import threading
from typing import Any, Dict

class ConfigManager:
    _instance = None
    _config: Dict[str, Any] = {}
    _lock = threading.Lock()

    def __new__(cls, *args, **kwargs):
        if not cls._instance:
            cls._instance = super(ConfigManager, cls).__new__(cls)
        return cls._instance

    def __init__(self, config_path: str = "config.yaml"):
        self.api_keys_path = "data/api_keys.yaml"
        # 确保只加载一次
        if not self._config:
            self.load_config(config_path)

    def _merge_dicts(self, dict1: dict, dict2: dict) -> None:
        """深度合并两个字典"""
        for k, v in dict2.items():
            if k in dict1 and isinstance(dict1[k], dict) and isinstance(v, dict):
                self._merge_dicts(dict1[k], v)
            else:
                dict1[k] = v

    def load_config(self, config_path: str) -> None:
        if not os.path.exists(config_path):
            raise FileNotFoundError(f"Configuration file not found at: {os.path.abspath(config_path)}")
        
        with open(config_path, "r", encoding="utf-8") as f:
            try:
                self._config = yaml.safe_load(f) or {}
            except yaml.YAMLError as e:
                raise ValueError(f"Error parsing YAML configuration file: {e}")
                
        # 增量加载并合并敏感 API 配置
        if os.path.exists(self.api_keys_path):
            with open(self.api_keys_path, "r", encoding="utf-8") as f:
                try:
                    local_keys = yaml.safe_load(f) or {}
                    self._merge_dicts(self._config, local_keys)
                except Exception as e:
                    print(f"Warning: Failed to load local API keys: {e}")

    def get(self, key_path: str, default: Any = None) -> Any:
        """
        通过以点分隔的路径获取配置项，例如: get("server.host")
        """
        keys = key_path.split(".")
        value = self._config
        for key in keys:
            if isinstance(value, dict) and key in value:
                value = value[key]
            else:
                return default
        return value

    @property
    def raw_config(self) -> Dict[str, Any]:
        return self._config

    def set(self, key_path: str, value: Any) -> None:
        """
        通过以点分隔的路径设置配置项，例如: set("models.api.openai.api_key", "sk-xxx")
        """
        with self._lock:
            keys = key_path.split(".")
            target = self._config
            for key in keys[:-1]:
                if key not in target or not isinstance(target[key], dict):
                    target[key] = {}
                target = target[key]
            target[keys[-1]] = value

    def save_config(self, config_path: str = "config.yaml") -> None:
        """
        将当前的配置项持久化写回 config.yaml 文件中
        """
        with open(config_path, "w", encoding="utf-8") as f:
            yaml.safe_dump(self._config, f, default_flow_style=False, allow_unicode=True)

    def save_api_keys(self) -> None:
        """
        专门持久化保存敏感 API 密钥和连接配置至独立的 data/api_keys.yaml 中，
        使得主 config.yaml 始终为只读状态，其注释和格式永不丢失。
        """
        with self._lock:
            api_config = self.get("models.api", {})
            if not api_config:
                return
                
            os.makedirs(os.path.dirname(self.api_keys_path), exist_ok=True)
            with open(self.api_keys_path, "w", encoding="utf-8") as f:
                yaml.safe_dump({"models": {"api": api_config}}, f, default_flow_style=False, allow_unicode=True)
