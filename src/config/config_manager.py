import os
import yaml
import threading
from typing import Any, Dict
from urllib.parse import unquote, urlparse

class ConfigManager:
    _instance = None
    _config: Dict[str, Any] = {}
    _config_path: str | None = None
    _lock = threading.Lock()
    _sensitive_key_suffixes = (
        ".password",
        ".api_key",
        ".admin_api_key",
        ".access_key",
        ".secret_key",
    )

    def __new__(cls, *args, **kwargs):
        if not cls._instance:
            cls._instance = super(ConfigManager, cls).__new__(cls)
        return cls._instance

    def __init__(self, config_path: str = "config.yaml"):
        if not self._config or self._is_explicit_non_default_path(config_path):
            self.load_config(config_path)

    def _normalize_config_path(self, config_path: str) -> str:
        return os.path.abspath(os.fspath(config_path))

    def _is_explicit_non_default_path(self, config_path: str) -> bool:
        return self._normalize_config_path(config_path) != self._normalize_config_path("config.yaml")

    def _get_from_mapping(self, data: Dict[str, Any], key_path: str, default: Any = None) -> Any:
        value: Any = data
        for key in key_path.split("."):
            if isinstance(value, dict) and key in value:
                value = value[key]
            else:
                return default
        return value

    def _resolve_api_keys_path(self) -> str:
        path = os.getenv("API_KEYS_PATH") or self._get_from_mapping(self._config, "secrets.api_keys_path")
        if not path:
            raise ValueError("Missing required configuration: secrets.api_keys_path or API_KEYS_PATH")
        return path

    def _get_database_url_value(self, key_path: str) -> Any:
        database_url = os.getenv("DATABASE_URL")
        if not database_url or not key_path.startswith("database."):
            return None

        parsed = urlparse(database_url)
        scheme = (parsed.scheme or "").split("+", 1)[0].lower()
        if scheme == "postgres":
            scheme = "postgresql"

        url_values = {
            "database.db_type": scheme or None,
            "database.host": parsed.hostname,
            "database.port": parsed.port,
            "database.user": unquote(parsed.username) if parsed.username is not None else None,
            "database.password": unquote(parsed.password) if parsed.password is not None else None,
            "database.name": unquote(parsed.path.lstrip("/")) if parsed.path else None,
        }
        return url_values.get(key_path)

    def _merge_dicts(self, dict1: dict, dict2: dict) -> None:
        """深度合并两个字典"""
        for k, v in dict2.items():
            if k in dict1 and isinstance(dict1[k], dict) and isinstance(v, dict):
                self._merge_dicts(dict1[k], v)
            else:
                dict1[k] = v

    def _normalize_value(self, key_path: str, value: Any, default: Any = None) -> Any:
        if (
            isinstance(value, str)
            and value.startswith("YOUR_")
            and self._is_sensitive_key(key_path)
        ):
            return default
        return value

    def _is_sensitive_key(self, key_path: str) -> bool:
        return any(key_path.endswith(suffix) for suffix in self._sensitive_key_suffixes)

    def load_config(self, config_path: str) -> None:
        if not os.path.exists(config_path):
            raise FileNotFoundError(f"Configuration file not found at: {os.path.abspath(config_path)}")

        self._config_path = self._normalize_config_path(config_path)
        with open(config_path, "r", encoding="utf-8") as f:
            try:
                self._config = yaml.safe_load(f) or {}
            except yaml.YAMLError as e:
                raise ValueError(f"Error parsing YAML configuration file: {e}")

        # 增量加载并合并敏感 API 配置
        api_keys_path = self._resolve_api_keys_path()
        if os.path.exists(api_keys_path):
            with open(api_keys_path, "r", encoding="utf-8") as f:
                try:
                    local_keys = yaml.safe_load(f) or {}
                    self._merge_dicts(self._config, local_keys)
                except Exception as e:
                    print(f"Warning: Failed to load local API keys: {e}")

    def get(self, key_path: str, default: Any = None) -> Any:
        """
        通过以点分隔的路径获取配置项，例如: get("server.host")
        优先支持从环境变量加载以防范硬编码泄露敏感信息，例如 server.host -> SERVER_HOST。
        同时支持常见标准的环境变量名。
        """
        # 1. 优先映射常见大模型的标准环境变量名
        standard_env_mappings = {
            "models.api.openai.api_key": "OPENAI_API_KEY",
            "models.api.claude.api_key": "CLAUDE_API_KEY",
            "models.api.domestic.api_key": "DEEPSEEK_API_KEY",
            "celery.broker_url": "REDIS_URL",
            "celery.result_backend": "REDIS_URL",
            "server.auth.api_key": "SYSTEM_API_KEY",
            "server.auth.admin_api_key": "SYSTEM_ADMIN_API_KEY",
        }
        if key_path in standard_env_mappings:
            env_val_std = os.getenv(standard_env_mappings[key_path])
            if env_val_std is not None:
                return self._normalize_value(key_path, env_val_std, default)

        # 2. 转换点分隔路径为标准环境变量格式，例如 server.port -> SERVER_PORT
        env_key = key_path.replace(".", "_").upper()
        env_val = os.getenv(env_key)
        if env_val is not None:
            if self._is_sensitive_key(key_path):
                return self._normalize_value(key_path, env_val, default)

            # 基础类型自适应转换
            if env_val.lower() == "true":
                return True
            if env_val.lower() == "false":
                return False
            try:
                if "." in env_val:
                    return float(env_val)
                return int(env_val)
            except ValueError:
                return self._normalize_value(key_path, env_val, default)

        # 3. 兼容 Docker / PaaS 常见的统一数据库连接串注入。
        database_url_value = self._get_database_url_value(key_path)
        if database_url_value is not None:
            return self._normalize_value(key_path, database_url_value, default)

        # 4. 回退从内存 YAML 配置中读取
        return self._normalize_value(key_path, self._get_from_mapping(self._config, key_path, default), default)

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

            api_keys_path = self._resolve_api_keys_path()
            os.makedirs(os.path.dirname(api_keys_path), exist_ok=True)
            with open(api_keys_path, "w", encoding="utf-8") as f:
                yaml.safe_dump({"models": {"api": api_config}}, f, default_flow_style=False, allow_unicode=True)
