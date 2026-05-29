import os
import sys

# 动态将项目 bin 目录加入系统 PATH，以便 OpenCV (cv2) 在 Windows 下无缝加载 openh264 等运行时库
bin_dir = os.path.abspath("bin")
if os.path.exists(bin_dir):
    os.environ["PATH"] = bin_dir + os.pathsep + os.environ.get("PATH", "")

import uvicorn
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from src.config.config_manager import ConfigManager
from src.db.db_manager import DBManager
from src.api.routes import router as api_router

def create_app() -> FastAPI:
    """
    应用构建工厂，负责组合各个高内聚模块。
    符合单一职责与依赖注入原则。
    """
    # 0. 配置全局系统化日志
    from src.config.logger_config import configure_logging
    configure_logging()

    from contextlib import asynccontextmanager
    @asynccontextmanager
    async def lifespan(fastapi_app: FastAPI):
        # Startup phase
        yield
        # Shutdown phase (Graceful Shutdown)
        print("Shutting down platform server gracefully...")
        # 1. 释放所有残留的文件锁
        try:
            config_mgr = fastapi_app.state.config
            gpu_lock_path = config_mgr.get("training.gpu_lock_file", "data/locks/finetune.lock")
            locks_dir = os.path.dirname(os.path.abspath(gpu_lock_path))
            if os.path.exists(locks_dir):
                from src.config.file_lock import CrossPlatformFileLock
                for filename in os.listdir(locks_dir):
                    if filename.endswith(".lock"):
                        lock_path = os.path.join(locks_dir, filename)
                        try:
                            test_lock = CrossPlatformFileLock(lock_path)
                            if test_lock.acquire(timeout=0.1):
                                test_lock.release()
                            if os.path.exists(lock_path):
                                os.remove(lock_path)
                                print(f"Cleaned lock file on graceful shutdown: {filename}")
                        except Exception:
                            pass
        except Exception as lock_ex:
            print(f"Warning: Failed to cleanup locks during shutdown: {lock_ex}")

        # 2. 将正在运行中的本地异步视频处理任务状态回滚为 failed
        try:
            db_mgr = fastapi_app.state.db
            tasks = db_mgr.get_all_video_tasks()
            for t in tasks:
                if t["status"] == "processing":
                    db_mgr.update_video_task(
                        task_id=t["task_id"],
                        status="failed",
                        progress=t["progress"],
                        message="Server shut down abruptly. Task terminated."
                    )
                    print(f"Aborted video processing task: {t['task_id']}")
        except Exception as task_ex:
            print(f"Warning: Failed to rollback processing tasks during shutdown: {task_ex}")

        # 3. 将正在运行中的微调状态重置为 failed，防止死锁
        try:
            from src.trainer.celery_app import read_training_status, write_training_status
            train_status = read_training_status()
            if train_status and train_status.get("status") == "training":
                write_training_status({
                    "status": "failed",
                    "current_epoch": train_status.get("current_epoch", 0),
                    "total_epochs": train_status.get("total_epochs", 0),
                    "loss": train_status.get("loss", 0.0),
                    "accuracy": train_status.get("accuracy", 0.0),
                    "val_loss": train_status.get("val_loss", 0.0),
                    "val_accuracy": train_status.get("val_accuracy", 0.0),
                    "message": "Server shut down abruptly. Fine-tuning terminated.",
                    "save_path": ""
                })
                print("Reset training status to failed on graceful shutdown.")
        except Exception as train_ex:
            print(f"Warning: Failed to reset training status during shutdown: {train_ex}")

    app = FastAPI(
        title="智能数据爬取与标注处理平台后端 API",
        description="支持多源模型导入预标注、二值化滤波图像管道处理、异步微调反哺的后端服务系统",
        version="1.0.0",
        lifespan=lifespan
    )

    # 1. 挂载全局配置文件（单例模式）
    config = ConfigManager(config_path="config.yaml")
    app.state.config = config

    # 启动后台临时多媒体与数据集导出 ZIP 定时垃圾回收线程，避免长期运行磁盘耗尽
    from src.processor.cleanup_worker import start_cleanup_worker
    start_cleanup_worker(config)

    # 2. 挂载数据库连接器
    db = DBManager(config)
    app.state.db = db

    # 2.5 启动冷重置逻辑：消除因前次宕机/强杀残留的 training 状态死锁
    try:
        from src.trainer.celery_app import write_training_status
        write_training_status({
            "status": "idle",
            "current_epoch": 0,
            "total_epochs": 0,
            "loss": 0.0,
            "accuracy": 0.0,
            "val_loss": 0.0,
            "val_accuracy": 0.0,
            "message": "System is idle.",
            "save_path": ""
        })
    except Exception as ex:
        print(f"Warning: Failed to reset training status: {ex}")
        
    # 清理并消除崩盘残留的无主物理锁文件 (*.lock)，防止物理文件在 Locks 目录堆积
    try:
        gpu_lock_path = config.get("training.gpu_lock_file", "data/locks/finetune.lock")
        locks_dir = os.path.dirname(os.path.abspath(gpu_lock_path))
        if os.path.exists(locks_dir):
            from src.config.file_lock import CrossPlatformFileLock
            for filename in os.listdir(locks_dir):
                if filename.endswith(".lock"):
                    lock_path = os.path.join(locks_dir, filename)
                    test_lock = CrossPlatformFileLock(lock_path)
                    if test_lock.acquire():
                        test_lock.release()
                        try:
                            if os.path.exists(lock_path):
                                os.remove(lock_path)
                                print(f"Cleaned orphaned lock file on startup: {filename}")
                        except Exception:
                            pass
    except Exception as ex:
        print(f"Warning: Failed to clean orphaned lock files on startup: {ex}")

    # 3. 配置跨域中间件 (便于前后端分离开发调试，动态从配置文件读取 CORS Origins 列表)
    origins = config.get("server.allow_origins", ["*"])
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # 3.5 注册全局统一异常处理器，防系统抛出裸露 HTML，并在日志中深度跟踪调用回溯
    from fastapi import Request
    from fastapi.responses import JSONResponse
    import traceback
    import logging
    
    logger = logging.getLogger("logger_config")
    
    @app.exception_handler(Exception)
    async def global_exception_handler(request: Request, exc: Exception):
        # 排除普通的 FastAPI 内部 HTTPException，只拦截 500 等业务严重故障
        from fastapi.exceptions import HTTPException as FastAPIHTTPException
        if isinstance(exc, FastAPIHTTPException):
            return JSONResponse(
                status_code=exc.status_code,
                content={"status": "error", "detail": exc.detail}
            )
        
        logger.error(f"Unhandled Exception caught on route {request.url.path}: {str(exc)}")
        logger.error(traceback.format_exc())
        return JSONResponse(
            status_code=500,
            content={"status": "error", "detail": f"Internal system anomaly: {str(exc)}"}
        )

    # 4. 挂载路由
    app.include_router(api_router, prefix="/api")

    # 5. 挂载前端静态文件托管 (从配置文件读取路径，无硬编码)
    import os
    from fastapi.staticfiles import StaticFiles
    static_dir = config.get("server.static_dir")
    if static_dir and os.path.exists(static_dir):
        app.mount("/", StaticFiles(directory=static_dir, html=True), name="frontend")
        print(f"Mounted frontend static files from: {static_dir}")

    return app

app = create_app()

if __name__ == "__main__":
    # 从配置文件中动态读取 Host 和 Port，严禁硬编码
    config_mgr = ConfigManager()
    host = config_mgr.get("server.host", "127.0.0.1")
    port = config_mgr.get("server.port", 8000)
    debug = config_mgr.get("server.debug", True)
    
    print(f"Starting server at http://{host}:{port}")
    uvicorn.run("main:app", host=host, port=port, reload=debug)
