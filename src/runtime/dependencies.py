import threading
from typing import Any, Optional

from src.config.config_manager import ConfigManager


class RuntimeContext:
    def __init__(self):
        self._config: Optional[ConfigManager] = None
        self._db: Any = None
        self._lock = threading.RLock()

    def set(self, *, config: Optional[ConfigManager] = None, db: Any = None) -> None:
        with self._lock:
            if config is not None:
                self._config = config
            if db is not None:
                self._db = db

    def clear(self) -> None:
        with self._lock:
            self._config = None
            self._db = None

    def get_config(self) -> ConfigManager:
        with self._lock:
            if self._config is None:
                self._config = ConfigManager()
            return self._config

    def get_db(self) -> Any:
        with self._lock:
            if self._db is not None:
                return _resolve_db(self._db)

            from src.db.db_manager import DBManager

            self._db = DBManager(self.get_config())
            return self._db


_runtime_context = RuntimeContext()


def set_runtime_context(*, config: Optional[ConfigManager] = None, db: Any = None) -> None:
    _runtime_context.set(config=config, db=db)


def clear_runtime_context() -> None:
    _runtime_context.clear()


def get_runtime_config() -> ConfigManager:
    return _runtime_context.get_config()


def get_runtime_db() -> Any:
    return _runtime_context.get_db()


def _resolve_db(db: Any) -> Any:
    if hasattr(db, "get_if_initialized") and hasattr(db, "get"):
        return db.get()
    return db
