from typing import Any

from starlette.requests import HTTPConnection

from src.config.config_manager import ConfigManager


def get_config(request: HTTPConnection) -> ConfigManager:
    return request.app.state.config


def get_db(request: HTTPConnection) -> Any:
    config = get_config(request)
    state_db = getattr(request.app.state, "db", None)
    if state_db is not None:
        if hasattr(state_db, "get_if_initialized") and hasattr(state_db, "get"):
            db_mgr = state_db.get()
            # 即使通过 LazyDBManager 解包，也需要做是否需要刷新的检查，防止底层单例被其他用例篡改后未自愈
            if _should_refresh_db_manager(db_mgr, config):
                from src.db.db_manager import DBManager
                db_mgr = DBManager(config)
                state_db._db = db_mgr
            return db_mgr
        if _should_refresh_db_manager(state_db, config):
            from src.db.db_manager import DBManager

            db = DBManager(config)
            request.app.state.db = db
            return db
        return state_db

    from src.db.db_manager import DBManager

    db = DBManager(config)
    request.app.state.db = db
    return db


def _should_refresh_db_manager(state_db: Any, config: ConfigManager) -> bool:
    if state_db.__class__.__name__ != "DBManager":
        return False

    current_db_type = config.get("database.db_type")
    if getattr(state_db, "_last_db_type", None) != current_db_type:
        return True

    if current_db_type != "sqlite":
        return False

    current_sqlite_path = config.get("database.sqlite_path")
    if getattr(state_db, "db_path", None) != current_sqlite_path:
        return True

    import os

    return not os.path.exists(os.path.abspath(current_sqlite_path))
