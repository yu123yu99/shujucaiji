import os
import logging
from logging.handlers import RotatingFileHandler
from src.config.config_manager import ConfigManager

_logger_configured = False

def configure_logging() -> None:
    """
    全局日志系统配置器。
    从全局配置 config.yaml 中动态加载日志目录、日志级别及大小切分规则，消除硬编码。
    符合单一职责（SRP）与开闭原则（OCP）。
    """
    global _logger_configured
    if _logger_configured:
        return
        
    config = ConfigManager()
    level_str = config.get("logging.level", "INFO").upper()
    logs_dir = config.get("storage.logs_dir", "data/logs")
    max_bytes = int(config.get("logging.max_bytes", 10485760))
    backup_count = int(config.get("logging.backup_count", 5))
    
    # 动态映射日志等级
    level = getattr(logging, level_str, logging.INFO)
    
    os.makedirs(logs_dir, exist_ok=True)
    log_file = os.path.join(logs_dir, "app.log")
    
    # 创建格式化模版，包含时间、级别、线程名称、日志名称和原始消息，利于高并发调试排错
    formatter = logging.Formatter(
        "[%(asctime)s] [%(levelname)s] [%(name)s] [%(threadName)s] - %(message)s"
    )
    
    root_logger = logging.getLogger()
    root_logger.setLevel(level)
    
    # 清理可能存在的历史 Handlers（如 Uvicorn 重载产生残留的情况），防止日志重复打印
    if root_logger.hasHandlers():
        root_logger.handlers.clear()
        
    # 1. 终端标准输出流处理器
    console_handler = logging.StreamHandler()
    console_handler.setFormatter(formatter)
    console_handler.setLevel(level)
    root_logger.addHandler(console_handler)
    
    # 2. 滚动物理文件处理器，限制最大字节防止磁盘被打满
    try:
        file_handler = RotatingFileHandler(
            log_file, maxBytes=max_bytes, backupCount=backup_count, encoding="utf-8"
        )
        file_handler.setFormatter(formatter)
        file_handler.setLevel(level)
        root_logger.addHandler(file_handler)
    except Exception as e:
        print(f"Warning: Failed to initialize log file writer: {e}")
        
    _logger_configured = True
    logging.getLogger("logger_config").info("Standardized logging system initialized successfully.")
