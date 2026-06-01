import os
import sys

def kill_project_python_zombies():
    try:
        import psutil
        import json
        current_pid = os.getpid()
        
        # 懒加载全局配置
        from src.config.config_manager import ConfigManager
        config = ConfigManager()
        gpu_lock_path = config.get("training.gpu_lock_file", "data/locks/finetune.lock")
        locks_dir = os.path.dirname(os.path.abspath(gpu_lock_path))
        
        if not os.path.exists(locks_dir):
            return
            
        print("[Zombie Cleaner] Running surgical process diagnostic on lock files...")
        for filename in os.listdir(locks_dir):
            if filename.endswith(".lock"):
                lock_path = os.path.join(locks_dir, filename)
                try:
                    if not os.path.exists(lock_path):
                        continue
                    with open(lock_path, "r", encoding="utf-8") as f:
                        content = f.read().strip()
                    
                    pid = 0
                    if content.startswith("{"):
                        data = json.loads(content)
                        pid = int(data.get("pid", 0))
                    elif ":" in content:
                        pid = int(content.split(":")[0])
                    else:
                        try:
                            pid = int(content)
                        except ValueError:
                            pass
                            
                    if pid > 0 and pid != current_pid:
                        try:
                            # 判定进程是否真的存在且为 python 进程
                            proc = psutil.Process(pid)
                            proc_name = proc.name().lower()
                            if "python" in proc_name:
                                print(f"[Zombie Cleaner] Found zombie process PID {pid} holding lock {filename}. Forcefully killing it...")
                                proc.kill()
                                print(f"[Zombie Cleaner] Successfully killed zombie PID {pid}.")
                        except (psutil.NoSuchProcess, psutil.AccessDenied):
                            pass
                        
                        # 强行删除物理锁文件
                        try:
                            if os.path.exists(lock_path):
                                os.remove(lock_path)
                        except Exception:
                            pass
                except Exception as err:
                    print(f"[Zombie Cleaner Warning] Failed to process lock file {filename}: {err}")
    except Exception as e:
        print(f"Warning: Failed to run zombie project process cleaner: {e}")

kill_project_python_zombies()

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
    print("[Debug Startup] 0.configure_logging completed successfully.")

    from contextlib import asynccontextmanager
    @asynccontextmanager
    async def lifespan(fastapi_app: FastAPI):
        # Startup phase
        print("[Startup SafeGuard] Pre-checking Redis/Celery connectivity...")
        from src.config.redis_client import get_redis_client
        r_client = get_redis_client()
        if r_client is None:
            print("[Startup SafeGuard] ⚠️ WARNING: Redis is unreachable or Celery workers are offline! High-overhead async tasks (like fine-tuning) will run in degraded local mode.")
        else:
            print("[Startup SafeGuard] Redis is connected. System is fully operational.")

        # 自适应预生成并导出端侧目标拟合 ONNX 模型，绝对禁止硬编码
        fitter_path = os.path.join("data", "models", "bbox_fitter.onnx")
        if not os.path.exists(fitter_path):
            print("[Startup SafeGuard] 端侧拟合器模型不存在。正在自适应生成模型权重...")
            from src.inference.export_bbox_fitter import export_default_fitter_model
            export_default_fitter_model(fitter_path)

        yield
        # Shutdown phase (Graceful Shutdown)
        print("Shutting down platform server gracefully...")
        # 0. 优雅终止垃圾清理后台线程
        try:
            from src.processor.cleanup_worker import stop_cleanup_worker
            stop_cleanup_worker()
        except Exception as cleanup_ex:
            print(f"Warning: Failed to stop cleanup worker during shutdown: {cleanup_ex}")
        # 1. 释放所有残留的文件锁
        try:
            config_mgr = fastapi_app.state.config
            gpu_lock_path = config_mgr.get("training.gpu_lock_file")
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
    print("[Debug Startup] 1.config loaded. Cleaning locks...")

    # 1.5 清理并消除崩盘残留的无主物理锁文件 (*.lock)，防止物理文件在 Locks 目录堆积，保障 DB 初始化不被锁死
    try:
        gpu_lock_path = config.get("training.gpu_lock_file")
        locks_dir = os.path.dirname(os.path.abspath(gpu_lock_path))
        if os.path.exists(locks_dir):
            import json
            for filename in os.listdir(locks_dir):
                if filename.endswith(".lock"):
                    lock_path = os.path.join(locks_dir, filename)
                    try:
                        if os.path.exists(lock_path):
                            # 解析锁文件里的 PID 强力清除僵尸
                            try:
                                with open(lock_path, "r", encoding="utf-8") as f:
                                    content = f.read().strip()
                                    pid = 0
                                    if content.startswith("{"):
                                        data = json.loads(content)
                                        pid = int(data.get("pid", 0))
                                    elif ":" in content:
                                        pid = int(content.split(":")[0])
                                    else:
                                        pid = int(content)
                                    
                                    if pid > 0 and pid != os.getpid():
                                        try:
                                            import signal
                                            print(f"[Startup SafeGuard] 检测到残留僵尸进程 PID {pid} 独占锁 {filename}，正在强力清理...")
                                            os.kill(pid, signal.SIGKILL if sys.platform != 'win32' else 9)
                                        except Exception:
                                            pass
                            except Exception:
                                pass
                            
                            # 强行删除物理锁文件
                            os.remove(lock_path)
                            print(f"[Startup SafeGuard] 成功强力物理粉碎残留锁文件: {filename}")
                    except Exception as err:
                        print(f"[Startup SafeGuard] 尝试强力粉碎锁文件 {filename} 失败: {err}")
    except Exception as ex:
        print(f"Warning: Failed to clean orphaned lock files on startup: {ex}")

    # 2. 挂载数据库连接器
    print("[Debug Startup] 1.5.locks cleaned. Initializing DBManager...")
    db = DBManager(config)
    app.state.db = db
    print("[Debug Startup] 2.DBManager initialized successfully. Starting cleanup worker...")

    # 启动后台临时多媒体与数据集导出 ZIP 定时垃圾回收线程，避免长期运行磁盘耗尽
    from src.processor.cleanup_worker import start_cleanup_worker
    start_cleanup_worker(config, db=db)
    print("[Debug Startup] 2.2.cleanup worker started. Performing cold reset...")

    # 2.5 启动冷重置逻辑：消除因前次宕机/强杀残留的 training 状态死锁，防御任何底层 SQLite 超时等待，完全置于后台异步执行
    try:
        from src.trainer.celery_app import write_training_status
        import threading
        
        def async_cold_reset():
            try:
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
                print("[Debug Startup] 2.6.Async cold reset completed successfully in background.")
            except Exception as e:
                print(f"Warning: Async cold reset in background failed: {e}")
                
        threading.Thread(target=async_cold_reset, daemon=True, name="AsyncColdReset").start()
        print("[Debug Startup] 2.5.Async cold reset thread dispatched. Skipping lock block...")
    except Exception as ex:
        print(f"Warning: Failed to dispatch async cold reset thread: {ex}")
    print("[Debug Startup] 2.6.cold reset skipped/dispatched. Adding CORS middleware...")

    # 3. 配置跨域中间件 (便于前后端分离开发调试，动态从配置文件读取 CORS Origins 列表)
    origins = config.get("server.allow_origins")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    print("[Debug Startup] 3.CORS middleware added. Mounting API routes...")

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
    print("[Debug Startup] 4.API routes mounted. Mounting static files...")

    # 4.5 挂载 WebSocket 协作通知网关
    from fastapi import WebSocket, WebSocketDisconnect
    from src.api.websocket_manager import WebSocketConnectionManager
    import json
    
    @app.websocket("/ws")
    async def websocket_endpoint(websocket: WebSocket):
        manager = WebSocketConnectionManager()
        await manager.connect(websocket)
        try:
            while True:
                # 保持连接，接收任何可能的客户端消息，但以心跳或广播通知为主
                data = await websocket.receive_text()
                # 收到心跳可以原样返回 (Ping-Pong 链路保活)
                msg = json.loads(data)
                if msg.get("event") == "ping":
                    await websocket.send_text(json.dumps({"event": "pong"}))
                elif msg.get("event") == "lock_bbox_entity":
                    try:
                        image_id = int(msg.get("image_id"))
                        box_id = str(msg.get("box_id", "default_box"))
                        username = str(msg.get("username"))
                        
                        success, owner = manager.try_acquire_entity_lock(image_id, box_id, username, websocket)
                        if success:
                            await manager.broadcast({
                                "event": "lock_bbox_entity",
                                "image_id": image_id,
                                "box_id": box_id,
                                "username": username
                            })
                        else:
                            await websocket.send_text(json.dumps({
                                "event": "lock_failed",
                                "image_id": image_id,
                                "box_id": box_id,
                                "locked_by": owner
                            }))
                    except Exception as ex:
                        print(f"[WebSocket Lock Entity Error] {ex}")
                elif msg.get("event") == "unlock_bbox_entity":
                    try:
                        image_id = int(msg.get("image_id"))
                        box_id = str(msg.get("box_id", "default_box"))
                        username = str(msg.get("username"))
                        
                        manager.release_entity_lock(image_id, box_id, username)
                        await manager.broadcast({
                            "event": "unlock_bbox_entity",
                            "image_id": image_id,
                            "box_id": box_id,
                            "username": username
                        })
                    except Exception as ex:
                        print(f"[WebSocket Unlock Entity Error] {ex}")
                elif msg.get("event") in ["lock_bbox", "unlock_bbox", "move_bbox"]:
                    # 协作事件秒级强推广播
                    await manager.broadcast(msg)
        except WebSocketDisconnect:
            manager.disconnect(websocket)
        except Exception as ws_err:
            print(f"[WebSocket Error] An exception occurred: {ws_err}")
            manager.disconnect(websocket)

    # 5. 挂载前端静态文件托管 (从配置文件读取路径，无硬编码)
    from fastapi.staticfiles import StaticFiles
    
    # 挂载端侧 ONNX 拟合模型目录
    os.makedirs("data/models", exist_ok=True)
    app.mount("/models", StaticFiles(directory="data/models"), name="models")
    print("Mounted /models static files for ORT-Web client inference.")
    
    static_dir = config.get("server.static_dir")
    if static_dir and os.path.exists(static_dir):
        app.mount("/", StaticFiles(directory=static_dir, html=True), name="frontend")
        print(f"Mounted frontend static files from: {static_dir}")
    print("[Debug Startup] 5.Static files mounted. create_app completed.")


    return app

app = create_app()

if __name__ == "__main__":
    # 从配置文件中动态读取 Host 和 Port，严禁硬编码
    config_mgr = ConfigManager()
    host = config_mgr.get("server.host")
    port = config_mgr.get("server.port")
    debug = config_mgr.get("server.debug")
    
    print(f"Starting server at http://{host}:{port}")
    # 强制将 reload 设为 False，彻底保障在 Windows 无 TTY 后台环境下子进程能稳健拉起而不被挂起
    uvicorn.run("main:app", host=host, port=port, reload=False)
