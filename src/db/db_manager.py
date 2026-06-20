import os
import json
import logging
import random
import time
import threading
from typing import List, Dict, Any, Optional
from sqlalchemy import create_engine, event
from sqlalchemy.engine import URL
from sqlalchemy.orm import sessionmaker, scoped_session
from sqlalchemy.exc import OperationalError

from src.config.config_manager import ConfigManager
from src.db.database_url import build_database_url
from src.db.repositories.system_status_repo import SystemStatusRepository
from src.db.repositories.image_repo import ImageRepository
from src.db.repositories.annotation_repo import AnnotationRepository
from src.db.repositories.asset_repo import AssetRepository
from src.db.repositories.asset_processing_job_repo import AssetProcessingJobRepository
from src.db.repositories.asset_processing_job_event_repo import (
    AssetProcessingJobEventRepository,
)
from src.db.repositories.asset_processing_summary_repo import (
    AssetProcessingSummaryRepository,
)
from src.db.repositories.asset_processing_worker_repo import AssetProcessingWorkerRepository
from src.db.repositories.asset_workspace_repo import AssetWorkspaceRepository
from src.db.repositories.task_repo import TaskRepository
from src.db.repositories.crawler_session_repo import CrawlerSessionRepository
from src.db.repositories.crawler_site_profile_repo import CrawlerSiteProfileRepository
from src.db.repositories.crawler_job_repo import CrawlerJobRepository
from src.db.repositories.storage_integrity_repo import StorageIntegrityRepository
from src.db.repositories.dataset_version_repo import DatasetVersionRepository

# 声明一个全局线程写锁 (可重入锁 RLock)，将本进程内的所有写事务串行化，并避免嵌套重入死锁
_global_db_write_lock = threading.RLock()
logger = logging.getLogger(__name__)

def retry_on_db_locked():
    """
    SQLite 写锁自适应指数退避重试装饰器。
    所有参数在运行时从 ConfigManager 单例读取，防御高并发写锁定，不作硬编码。
    新增了进程内应用级全局写锁序列化 (Write Serialization) 机制，从源头消灭同进程多线程竞争死锁。
    对于 PostgreSQL 或其他高并发数据库，自适应无锁放行以发挥最大并发性能。
    """
    def decorator(func):
        def wrapper(*args, **kwargs):
            from src.config.config_manager import ConfigManager
            config = ConfigManager()

            # 自适应获取当前 DB 类型，避免在 PostgreSQL 下强加物理/进程锁
            db_manager_instance = args[0] if args and hasattr(args[0], "_last_db_type") else None
            db_type = db_manager_instance._last_db_type if db_manager_instance else config.get("database.db_type", "sqlite")

            if db_type != "sqlite":
                return func(*args, **kwargs)

            max_retries = int(config.get("database.max_retries", 5))
            initial_delay = float(config.get("database.retry_delay_seconds", 0.1))
            backoff_factor = 2.0

            # 使用全局写锁，序列化所有通过该装饰器运行的写入操作
            with _global_db_write_lock:
                delay = initial_delay
                last_err = None
                for attempt in range(max_retries):
                    try:
                        return func(*args, **kwargs)
                    except OperationalError as e:
                        if "database is locked" in str(e).lower():
                            last_err = e
                            # 指数退避加随机抖动，腾出CPU时间片
                            sleep_time = delay + random.uniform(0.01, 0.1)
                            time.sleep(sleep_time)
                            delay *= backoff_factor
                            continue
                        raise e
                logger.error("Database write failed after %s attempts: %s", max_retries, last_err)
                logger.warning(
                    "检测到 SQLite 物理磁盘锁高并发冲突锁死。"
                    "在多人协同或多端并发写入场景下，SQLite 存在天然的物理并发瓶颈。"
                    "强烈建议您在生产部署时切换至系统已原生适配支持的 PostgreSQL。"
                    "您只需修改 config.yaml 中的 database.db_type 为 'postgresql'，"
                    "配置对应连接参数，系统将自动激活 PostgreSQL 物理连接池并支持一键 migrate_to_postgresql() 数据无缝迁移。"
                )
                raise last_err
        return wrapper
    return decorator

class DBManager:
    """
    基于 SQLAlchemy ORM 实现的数据库管理底座模块。
    通过 SOLID 模块化解耦重构，核心 CRUD 逻辑全部下沉到独立 Repositories，解除“上帝对象”堆叠。
    保持原有外部接口 100% 完美无缝透传兼容。
    """
    _instance = None
    _lock = threading.Lock()

    def __new__(cls, *args, **kwargs):
        with cls._lock:
            if cls._instance is None:
                cls._instance = super(DBManager, cls).__new__(cls)
                cls._instance._initialized = False
            return cls._instance

    def __init__(self, config_manager: ConfigManager):
        if getattr(self, "_initialized", False):
            # 如果配置的 sqlite_path 或 db_type 发生了改变，强制重新初始化 engine，以便在测试套件中无缝切换隔离环境
            current_sqlite_path = config_manager.get("database.sqlite_path", "data/database.db")
            current_db_type = config_manager.get("database.db_type", "sqlite")
            if getattr(self, "db_path", None) == current_sqlite_path and getattr(self, "_last_db_type", None) == current_db_type:
                # 若为 SQLite 且物理数据库文件已被测试物理强删（teardown 触发），也强制重新初始化并建表自愈
                if current_db_type != "sqlite" or os.path.exists(os.path.abspath(current_sqlite_path)):
                    return
            # 否则，关闭旧的 engine，以便重置连接
            try:
                self.Session.remove()
                self.engine.dispose()
            except Exception:
                pass

        self.config = config_manager
        self.db_path = self.config.get("database.sqlite_path", "data/database.db")
        db_type = self.config.get("database.db_type", "sqlite")
        self._last_db_type = db_type
        sqlite_db_path = os.path.abspath(self.db_path)
        sqlite_db_existed_before_init = os.path.exists(sqlite_db_path)

        # 确保数据库所在的文件夹存在
        os.makedirs(os.path.dirname(self.db_path), exist_ok=True)

        use_fallback_sqlite = False
        if db_type in ("postgresql", "mysql"):
            allow_sqlite_fallback = bool(self.config.get("database.allow_sqlite_fallback", False))
            pool_size = int(self.config.get("database.pool_size", 10))
            max_overflow = int(self.config.get("database.max_overflow", 20))
            pool_recycle = int(self.config.get("database.pool_recycle", 1800))
            pool_timeout = float(self.config.get("database.pool_timeout", 30.0))
            pool_pre_ping = bool(self.config.get("database.pool_pre_ping", True))

            host = self.config.get("database.host")
            port = self.config.get("database.port")
            user = self.config.get("database.user")
            password = self.config.get("database.password")
            db_name = self.config.get("database.name")

            try:
                missing = [
                    key for key, value in {
                        "database.host": host,
                        "database.port": port,
                        "database.user": user,
                        "database.password": password,
                        "database.name": db_name,
                    }.items()
                    if value in (None, "")
                ]
                if missing:
                    raise RuntimeError(f"Missing required database configuration: {', '.join(missing)}")

                port = int(port)

                db_url = build_database_url(self.config)

                self.engine = create_engine(
                    db_url,
                    pool_size=pool_size,
                    max_overflow=max_overflow,
                    pool_recycle=pool_recycle,
                    pool_timeout=pool_timeout,
                    pool_pre_ping=pool_pre_ping,
                    echo=False
                )
                # 握手测试连接性以判定是否降级自愈
                with self.engine.connect() as conn:
                    pass
            except Exception as conn_err:
                err_str = str(conn_err).lower()
                is_db_not_exist = "database" in err_str and ("does not exist" in err_str or "不存在" in err_str)

                # 针对 PostgreSQL 数据库不存在的情况，尝试以 postgres 管理库身份自动建库
                if is_db_not_exist and db_type == "postgresql" and host and user and db_name:
                    try:
                        logger.info("PostgreSQL 数据库 '%s' 不存在。正在尝试自动创建...", db_name)
                        admin_url = URL.create(
                            "postgresql",
                            username=user,
                            password=password,
                            host=host,
                            port=port,
                            database="postgres"
                        )
                        # 在 autocommit 模式下执行建库语句
                        admin_engine = create_engine(admin_url, isolation_level="AUTOCOMMIT")
                        with admin_engine.connect() as admin_conn:
                            from sqlalchemy import text
                            admin_conn.execute(text(f'CREATE DATABASE "{db_name}"'))
                        admin_engine.dispose()
                        logger.info("成功创建 PostgreSQL 数据库 '%s'。重新尝试连接...", db_name)

                        # 再次尝试连接
                        self.engine = create_engine(
                            db_url,
                            pool_size=pool_size,
                            max_overflow=max_overflow,
                            pool_recycle=pool_recycle,
                            pool_timeout=pool_timeout,
                            pool_pre_ping=pool_pre_ping,
                            echo=False
                        )
                        with self.engine.connect() as conn:
                            pass
                        conn_err = None  # 重新连接成功，清除错误标记
                    except Exception as create_err:
                        logger.error("自动创建数据库 '%s' 失败: %s", db_name, create_err)

                # 如果建库失败或遇到其他连接问题，且允许降级，则在此降级
                if conn_err is not None:
                    err_msg = ""
                    try:
                        # 在 Windows 等可能发生 GBK 编码异常的环境下，先尝试安全处理 args 中的字节或转为字符串
                        # 避免直接 str(conn_err) 隐式解码报错
                        parts = []
                        for arg in getattr(conn_err, "args", []):
                            if isinstance(arg, bytes):
                                try:
                                    parts.append(arg.decode('gbk', errors='replace'))
                                except Exception:
                                    parts.append(arg.decode('utf-8', errors='replace'))
                            else:
                                parts.append(str(arg))
                        if parts:
                            err_msg = " ".join(parts)
                        else:
                            err_msg = repr(conn_err)

                        # 再次进行 utf-8 解码的安全替换，防范万一
                        err_msg = err_msg.encode('utf-8', errors='replace').decode('utf-8', errors='replace')
                    except Exception:
                        try:
                            err_msg = repr(conn_err)
                        except Exception:
                            err_msg = "Unknown connection error"
                    logger.warning("无法连接到 %s 关系数据库: %s", db_type.upper(), err_msg)
                    if not allow_sqlite_fallback:
                        raise RuntimeError(
                            f"Unable to connect to configured {db_type.upper()} database. "
                            "Set database.allow_sqlite_fallback or DATABASE_ALLOW_SQLITE_FALLBACK=true "
                            "only for local development."
                        ) from conn_err
                    use_fallback_sqlite = True
                    logger.warning("已按配置降级至本地 SQLite 数据库运行...")

        if db_type == "sqlite" or use_fallback_sqlite:
            db_type = "sqlite"
            self._last_db_type = "sqlite"
            db_url = build_database_url(self.config)
            sqlite_timeout = float(self.config.get("database.sqlite_timeout", 30.0))
            self._sqlite_journal_mode = self.config.get("database.journal_mode", "WAL")
            self.engine = create_engine(
                db_url,
                connect_args={"timeout": sqlite_timeout},
                echo=False
            )

        # 注册 SQLite 特有的 WAL 模式设置事件
        def register_sqlite_pragmas(engine):
            @event.listens_for(engine, "connect")
            def set_sqlite_pragma(dbapi_connection, connection_record):
                cursor = dbapi_connection.cursor()
                try:
                    journal_mode = getattr(
                        self,
                        "_sqlite_journal_mode",
                        self.config.get("database.journal_mode", "WAL"),
                    )
                    cursor.execute(f"PRAGMA journal_mode={journal_mode};")
                except Exception as e:
                    logger.warning("Failed to set SQLite journal mode in SQLAlchemy connect: %s", e)
                cursor.close()

        if db_type == "sqlite":
            register_sqlite_pragmas(self.engine)

        from src.db.schema_manager import SchemaMigrator
        try:
            SchemaMigrator(self.engine, db_type).upgrade()
        except OperationalError as exc:
            fallback_journal_mode = self.config.get("database.sqlite_journal_fallback_mode", "OFF")
            sqlite_error = str(exc).lower()
            should_retry_sqlite = (
                db_type == "sqlite"
                and (
                    "disk i/o error" in sqlite_error
                    or "unable to open database file" in sqlite_error
                )
                and str(getattr(self, "_sqlite_journal_mode", "")).upper() != str(fallback_journal_mode).upper()
            )
            if not should_retry_sqlite:
                raise

            logger.warning(
                "SQLite schema initialization failed with journal mode %s; retrying with %s. Error: %s",
                getattr(self, "_sqlite_journal_mode", "unknown"),
                fallback_journal_mode,
                exc,
            )
            self.engine.dispose()
            if not sqlite_db_existed_before_init:
                for suffix in ("", "-journal", "-wal", "-shm"):
                    artifact_path = f"{sqlite_db_path}{suffix}"
                    try:
                        if os.path.exists(artifact_path):
                            os.remove(artifact_path)
                    except OSError as cleanup_err:
                        logger.warning(
                            "Failed to remove failed SQLite bootstrap artifact %s: %s",
                            artifact_path,
                            cleanup_err,
                        )
            self._sqlite_journal_mode = fallback_journal_mode
            self.engine = create_engine(
                db_url,
                connect_args={"timeout": sqlite_timeout},
                echo=False
            )
            register_sqlite_pragmas(self.engine)
            SchemaMigrator(self.engine, db_type).upgrade()

        # 创建线程安全的 Session 代理
        self.session_factory = sessionmaker(bind=self.engine)
        self.Session = scoped_session(self.session_factory)

        # 共享内存同步句柄
        self.shm_syncer = None
        try:
            from src.db.shared_memory_syncer import SharedMemorySyncer
            self.shm_syncer = SharedMemorySyncer(self.config)
        except Exception as shm_init_err:
            logger.warning("SharedMemorySyncer initialization skipped: %s", shm_init_err)

        # [SOLID 模块化解耦重构] 挂载具体的业务数据仓库，实现高内聚与职责单一
        # 必须先于去重服务的 init_bk_tree 初始化，以保证能正常读取 _image_repo 数据
        self._sys_repo = SystemStatusRepository(self)
        self._image_repo = ImageRepository(self)
        self._ann_repo = AnnotationRepository(self)
        self._asset_repo = AssetRepository(self)
        self._asset_processing_job_repo = AssetProcessingJobRepository(self)
        self._asset_processing_job_event_repo = AssetProcessingJobEventRepository(self)
        self._asset_processing_summary_repo = AssetProcessingSummaryRepository(self)
        self._asset_processing_worker_repo = AssetProcessingWorkerRepository(self)
        self._asset_workspace_repo = AssetWorkspaceRepository(self)
        self._task_repo = TaskRepository(self)
        self._crawler_session_repo = CrawlerSessionRepository(self)
        self._crawler_site_profile_repo = CrawlerSiteProfileRepository(self)
        self._crawler_job_repo = CrawlerJobRepository(self)
        self._storage_integrity_repo = StorageIntegrityRepository(self)
        self._dataset_version_repo = DatasetVersionRepository(self)

        # 实例化独立的去重服务组件
        from src.db.deduplication_service import DeduplicationService
        self.dedup_service = DeduplicationService(self)
        self.dedup_service.init_bk_tree()

        self._start_redis_listener()

        # 标记初始化已完成，保障单例模式防重复初始化威力
        self._initialized = True

    @property
    def bk_tree(self):
        return self.dedup_service.bk_tree

    @bk_tree.setter
    def bk_tree(self, value):
        self.dedup_service.bk_tree = value

    @property
    def _synced_shm_count(self):
        return self.dedup_service._synced_shm_count

    @_synced_shm_count.setter
    def _synced_shm_count(self, value):
        self.dedup_service._synced_shm_count = value

    @property
    def _last_max_hash_id(self):
        return self.dedup_service._last_max_hash_id

    @_last_max_hash_id.setter
    def _last_max_hash_id(self, value):
        self.dedup_service._last_max_hash_id = value

    @property
    def last_sync_time(self):
        return self.dedup_service.last_sync_time

    @last_sync_time.setter
    def last_sync_time(self, value):
        self.dedup_service.last_sync_time = value

    from contextlib import contextmanager
    @contextmanager
    def session_scope(self):
        """
        提供一个用于数据库事务处理的线程安全 Scope 上下文管理器。
        接管所有数据库 CRUD 事务，对于 SQLite 模式，通过进程级与进程间两级串行化锁，彻底杜绝 Database is locked 并发锁死。
        """
        db_type = self._last_db_type
        if db_type == "sqlite":
            with _global_db_write_lock:
                from src.config.file_lock import CrossPlatformFileLock
                lock_path = self.config.get("database.write_lock_file", "data/locks/db_write.lock")
                os.makedirs(os.path.dirname(lock_path), exist_ok=True)

                with CrossPlatformFileLock(lock_path):
                    session = self.Session()
                    try:
                        yield session
                        session.commit()
                    except Exception as e:
                        session.rollback()
                        raise e
                    finally:
                        self.Session.remove()
        else:
            session = self.Session()
            try:
                yield session
                session.commit()
            except Exception as e:
                session.rollback()
                raise e
            finally:
                self.Session.remove()

    def _start_redis_listener(self) -> None:
        """
        启动后台线程监听 Redis 的 BK-Tree 同步与异步任务进度事件，解决多 Worker 进程下状态不一致问题。
        将 Redis 客户端连接与心跳测试完全置于异步后台线程中执行，彻底杜绝主线程在网络握手时发生卡死挂起。
        符合单一职责与高可用降级原则。
        """
        def listener_worker():
            import json
            from src.config.redis_client import get_redis_client

            try:
                # 在后台线程中安全获取并测试 Redis 连接，避免卡死主进程
                r = get_redis_client()
                if r is None:
                    return

                pubsub = r.pubsub()
                pubsub.subscribe("shujucaiji:bktree_sync", "shujucaiji:task_progress")
                logger.debug("Redis BK-Tree sync and task progress listener thread started successfully.")

                for message in pubsub.listen():
                    if message['type'] == 'message':
                        try:
                            channel = message['channel'].decode('utf-8') if isinstance(message['channel'], bytes) else message['channel']
                            data_str = message['data'].decode('utf-8') if isinstance(message['data'], bytes) else message['data']
                            data = json.loads(data_str)

                            if channel == "shujucaiji:bktree_sync":
                                image_id = data.get("image_id")
                                image_hash = data.get("image_hash")
                                if self.bk_tree is not None and image_hash and image_id:
                                    try:
                                        self.bk_tree.insert(image_hash, image_id)
                                    except Exception:
                                        pass  # 忽略已存在的节点
                            elif channel == "shujucaiji:task_progress":
                                # 将进度广播发给所有在线的 WebSocket 客户端
                                from src.api.websocket_manager import WebSocketConnectionManager
                                ws_manager = WebSocketConnectionManager()
                                ws_manager.broadcast_sync(data)
                        except Exception as ex:
                            logger.warning("Error parsing message in Redis listener: %s", ex)
            except Exception as e:
                logger.warning("Redis BK-Tree sync listener thread exited: %s", e)

        import threading
        t = threading.Thread(target=listener_worker, daemon=True, name="RedisBKTreeListener")
        t.start()

    def _init_bk_tree(self) -> None:
        """
        [SOLID 转发] 转发初始化请求到 DeduplicationService 去重服务
        """
        self.dedup_service.init_bk_tree()

    def migrate_to_postgresql(self) -> bool:
        """
        一键平滑将 SQLite 数据库迁移至 PostgreSQL，支持增量断点续传、主键序列自愈和配置文件自动更新。
        符合单一职责与开闭原则。
        """
        from src.db.db_migrator import DBMigrationWizard
        wizard = DBMigrationWizard(self.config)
        return wizard.execute_migration()

    def sync_bk_tree(self, force: bool = False) -> None:
        """
        [SOLID 转发] 增量同步数据库与共享内存中的新指纹到全局 BK-Tree 内存缓存
        """
        self.dedup_service.sync_bk_tree(force=force)

    def _repo_call(self, repo: Any, method_name: str, *args: Any, write: bool = False, **kwargs: Any) -> Any:
        method = getattr(repo, method_name)
        if write and getattr(self, "_last_db_type", "sqlite") == "sqlite":
            return retry_on_db_locked()(method)(*args, **kwargs)
        return method(*args, **kwargs)

    def add_image(self, filename: str, local_path: str) -> int:
        result = self.add_image_with_asset(
            filename=filename,
            local_path=local_path,
        )
        return result["image_id"]

    def add_image_with_asset(
        self,
        *,
        filename: str,
        local_path: str,
        asset_context: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        image_id = self._repo_call(self._image_repo, "add_image", filename, local_path, write=True)
        asset = self._sync_legacy_image_asset(
            image_id=image_id,
            filename=filename,
            local_path=local_path,
            asset_context=asset_context,
        )
        return {
            "image_id": image_id,
            "asset": asset,
        }

    def add_images_batch(self, image_list: List[Dict[str, str]]) -> List[int]:
        image_ids = self._repo_call(self._image_repo, "add_images_batch", image_list, write=True)
        for item, image_id in zip(image_list, image_ids):
            if image_id is None:
                continue
            self._sync_legacy_image_asset(
                image_id=image_id,
                filename=item.get("filename"),
                local_path=item.get("local_path"),
            )
        return image_ids

    def get_all_images(self, include_missing: bool = True) -> List[Dict[str, Any]]:
        return self._repo_call(self._image_repo, "get_all_images", include_missing=include_missing)

    def get_image_by_id(self, image_id: int) -> Dict[str, Any]:
        return self._repo_call(self._image_repo, "get_image_by_id", image_id)

    def update_image_status(self, image_id: int, status: str) -> None:
        return self._repo_call(self._image_repo, "update_image_status", image_id, status, write=True)

    def delete_image(self, image_id: int) -> bool:
        return self._repo_call(self._image_repo, "delete_image", image_id, write=True)

    def update_image_hash(self, image_id: int, image_hash: str) -> bool:
        return self._repo_call(self._image_repo, "update_image_hash", image_id, image_hash, write=True)

    def get_all_active_hashes(self) -> List[Dict[str, Any]]:
        return self._repo_call(self._image_repo, "get_all_active_hashes")

    def get_all_hashes(self) -> List[Dict[str, Any]]:
        return self.get_all_active_hashes()

    def get_active_hashes_after_id(self, after_id: int) -> List[Dict[str, Any]]:
        return self._repo_call(self._image_repo, "get_active_hashes_after_id", after_id)

    def lock_image(self, image_id: int, username: str) -> bool:
        return self._repo_call(self._image_repo, "lock_image", image_id, username, write=True)

    def unlock_image(self, image_id: int, username: str) -> bool:
        return self._repo_call(self._image_repo, "unlock_image", image_id, username, write=True)

    def check_image_lock(self, image_id: int) -> dict:
        return self._repo_call(self._image_repo, "check_image_lock", image_id)

    def update_image_uncertainty(self, image_id: int, score: float) -> None:
        return self._repo_call(self._image_repo, "update_image_uncertainty", image_id, score, write=True)

    def get_active_recommend_images(self, limit: int = 10) -> List[Dict[str, Any]]:
        return self._repo_call(self._image_repo, "get_active_recommend_images", limit)

    def get_images_page(self, last_id: int, limit: int) -> List[Dict[str, Any]]:
        return self._repo_call(self._image_repo, "get_images_page", last_id, limit)

    def update_image_calibration(self, image_id: int, calibration: dict) -> None:
        return self._repo_call(self._image_repo, "update_image_calibration", image_id, calibration, write=True)

    def get_annotations_for_image(self, image_id: int) -> List[Dict[str, Any]]:
        return self._repo_call(self._ann_repo, "get_annotations_for_image", image_id)

    def save_annotations(self, image_id: int, annotation_type: str, ann_list: List[Dict[str, Any]]) -> None:
        return self._repo_call(
            self._ann_repo,
            "save_annotations",
            image_id,
            annotation_type,
            ann_list,
            write=True,
        )

    def save_annotations_batch(self, batch_data: List[Dict[str, Any]]) -> None:
        return self._repo_call(self._ann_repo, "save_annotations_batch", batch_data, write=True)

    def get_annotation_history(self, image_id: int, annotation_type: str) -> List[Dict[str, Any]]:
        return self._repo_call(self._ann_repo, "get_annotation_history", image_id, annotation_type)

    def rollback_annotation_version(self, image_id: int, annotation_type: str, target_version: int) -> bool:
        return self._repo_call(
            self._ann_repo,
            "rollback_annotation_version",
            image_id,
            annotation_type,
            target_version,
            write=True,
        )

    def get_all_labels(self, annotation_type: str) -> List[str]:
        return self._repo_call(self._ann_repo, "get_all_labels", annotation_type)

    def get_label_distribution(self, annotation_type: str) -> Dict[str, int]:
        return self._repo_call(self._ann_repo, "get_label_distribution", annotation_type)

    def get_labeled_dataset(self, annotation_type: str) -> List[Dict[str, Any]]:
        return self._repo_call(self._ann_repo, "get_labeled_dataset", annotation_type)

    def lock_image_fine_grained(self, image_id: int, annotation_type: str, username: str) -> bool:
        return self._repo_call(
            self._ann_repo,
            "lock_image_fine_grained",
            image_id,
            annotation_type,
            username,
            write=True,
        )

    def unlock_image_fine_grained(self, image_id: int, annotation_type: str, username: str) -> bool:
        return self._repo_call(
            self._ann_repo,
            "unlock_image_fine_grained",
            image_id,
            annotation_type,
            username,
            write=True,
        )

    def check_image_lock_fine_grained(self, image_id: int, annotation_type: str) -> dict:
        return self._repo_call(self._ann_repo, "check_image_lock_fine_grained", image_id, annotation_type)

    def save_lidar_annotations(
        self,
        image_id: int,
        label: str,
        box_pos: dict,
        box_size: dict,
        box_yaw: float,
        version: int = 1,
    ) -> bool:
        return self._repo_call(
            self._ann_repo,
            "save_lidar_annotations",
            image_id,
            label,
            box_pos,
            box_size,
            box_yaw,
            version,
            write=True,
        )

    def get_lidar_annotations(self, image_id: int) -> List[Dict[str, Any]]:
        return self._repo_call(self._ann_repo, "get_lidar_annotations", image_id)

    def set_system_status(self, key: str, value: str) -> None:
        return self._repo_call(self._sys_repo, "set_system_status", key, value, write=True)

    def get_system_status(self, key: str) -> Any:
        return self._repo_call(self._sys_repo, "get_system_status", key)

    def get_all_celery_workers(self) -> List[Dict[str, Any]]:
        return self._repo_call(self._sys_repo, "get_all_celery_workers")

    def delete_system_status(self, key: str) -> bool:
        return self._repo_call(self._sys_repo, "delete_system_status", key, write=True)

    def delete_expired_statuses(
        self,
        prefixes: List[str],
        max_age_seconds: float,
        now=None,
    ) -> int:
        return self._repo_call(
            self._sys_repo,
            "delete_expired_statuses",
            prefixes,
            max_age_seconds,
            now,
            write=True,
        )

    def delete_missing_export_statuses(self, prefix: str) -> int:
        return self._repo_call(self._sys_repo, "delete_missing_export_statuses", prefix, write=True)

    def add_video_task(self, task_id: str, video_path: str) -> None:
        result = self.add_video_task_with_asset(
            task_id=task_id,
            video_path=video_path,
        )
        return result["task_result"]

    def add_video_task_with_asset(
        self,
        *,
        task_id: str,
        video_path: str,
        asset_context: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        result = self._repo_call(self._task_repo, "add_video_task", task_id, video_path, write=True)
        asset = self._sync_legacy_video_asset(
            task_id=task_id,
            video_path=video_path,
            asset_context=asset_context,
        )
        return {
            "task_result": result,
            "asset": asset,
        }

    def _sync_legacy_image_asset(
        self,
        *,
        image_id: Any,
        filename: Any,
        local_path: Any,
        asset_context: Optional[Dict[str, Any]] = None,
    ) -> Optional[Dict[str, Any]]:
        if not bool(self.config.get("assets.legacy_sync.enabled", False)):
            return None
        try:
            from src.assets.legacy_sync import LegacyAssetSyncService

            return LegacyAssetSyncService(self.config, self).sync_image_record(
                image_id=image_id,
                filename=filename,
                local_path=local_path,
                asset_context=asset_context,
            )
        except Exception:
            if bool(self.config.get("assets.legacy_sync.strict", True)):
                raise
            logger.warning("Legacy image asset synchronization failed.", exc_info=True)
            return None

    def _sync_legacy_video_asset(
        self,
        *,
        task_id: Any,
        video_path: Any,
        asset_context: Optional[Dict[str, Any]] = None,
    ) -> Optional[Dict[str, Any]]:
        if not bool(self.config.get("assets.legacy_sync.enabled", False)):
            return None
        try:
            from src.assets.legacy_sync import LegacyAssetSyncService

            return LegacyAssetSyncService(self.config, self).sync_video_task(
                task_id=task_id,
                video_path=video_path,
                asset_context=asset_context,
            )
        except Exception:
            if bool(self.config.get("assets.legacy_sync.strict", True)):
                raise
            logger.warning("Legacy video asset synchronization failed.", exc_info=True)
            return None

    def update_video_task(
        self,
        task_id: str,
        status: str,
        progress: float,
        message: str,
        processed_path: str = None,
    ) -> None:
        return self._repo_call(
            self._task_repo,
            "update_video_task",
            task_id,
            status,
            progress,
            message,
            processed_path,
            write=True,
        )

    def get_video_task_by_id(self, task_id: str) -> Dict[str, Any]:
        return self._repo_call(self._task_repo, "get_video_task_by_id", task_id)

    def get_all_video_tasks(self) -> List[Dict[str, Any]]:
        return self._repo_call(self._task_repo, "get_all_video_tasks")

    def create_asset(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        return self._repo_call(self._asset_repo, "create_asset", payload, write=True)

    def get_asset(self, asset_id: str) -> Dict[str, Any]:
        return self._repo_call(self._asset_repo, "get_asset", asset_id)

    def update_asset_status(self, asset_id: str, status: str) -> Dict[str, Any]:
        return self._repo_call(
            self._asset_repo,
            "update_asset_status",
            asset_id,
            status,
            write=True,
        )

    def list_asset_children(self, parent_asset_id: str) -> List[Dict[str, Any]]:
        return self._repo_call(
            self._asset_repo,
            "list_asset_children",
            parent_asset_id,
        )

    def create_asset_workspace(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        return self._repo_call(
            self._asset_workspace_repo,
            "create_workspace",
            payload,
            write=True,
        )

    def get_asset_workspace(self, workspace_id: str) -> Dict[str, Any]:
        return self._repo_call(
            self._asset_workspace_repo,
            "get_workspace",
            workspace_id,
        )

    def list_asset_workspaces(self, **kwargs) -> Dict[str, Any]:
        return self._repo_call(
            self._asset_workspace_repo,
            "list_workspaces",
            **kwargs,
        )

    def add_asset_to_workspace(self, **kwargs) -> Dict[str, Any]:
        return self._repo_call(
            self._asset_workspace_repo,
            "add_asset_membership",
            write=True,
            **kwargs,
        )

    def list_asset_workspace_ids(self, asset_id: str) -> List[str]:
        return self._repo_call(
            self._asset_workspace_repo,
            "list_asset_workspace_ids",
            asset_id,
        )

    def summarize_assets(self, *, workspace_id: str = None) -> Dict[str, Any]:
        return self._repo_call(
            self._asset_repo,
            "summarize_assets",
            workspace_id=workspace_id,
        )

    def list_assets(
        self,
        *,
        modality: str = None,
        status: str = None,
        limit: int,
        offset: int,
        workspace_id: str = None,
    ) -> Dict[str, Any]:
        return self._repo_call(
            self._asset_repo,
            "list_assets",
            modality=modality,
            status=status,
            limit=limit,
            offset=offset,
            workspace_id=workspace_id,
        )

    def add_asset_annotation(
        self,
        asset_id: str,
        payload: Dict[str, Any],
    ) -> Dict[str, Any]:
        return self._repo_call(
            self._asset_repo,
            "add_asset_annotation",
            asset_id,
            payload,
            write=True,
        )

    def get_asset_annotations(
        self,
        asset_id: str,
        *,
        annotation_type: str = None,
        latest_only: bool = True,
    ) -> List[Dict[str, Any]]:
        return self._repo_call(
            self._asset_repo,
            "get_asset_annotations",
            asset_id,
            annotation_type=annotation_type,
            latest_only=latest_only,
        )

    def add_asset_annotations_batch(
        self,
        items: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        return self._repo_call(
            self._asset_repo,
            "add_asset_annotations_batch",
            items,
            write=True,
        )

    def persist_dataset_version(self, version: Dict[str, Any]) -> Dict[str, Any]:
        return self._repo_call(
            self._dataset_version_repo,
            "upsert_version",
            version,
            write=True,
        )

    def get_dataset_version(self, version_id: str) -> Dict[str, Any]:
        return self._repo_call(
            self._dataset_version_repo,
            "get_version",
            version_id,
        )

    def list_dataset_versions(self, *, workspace_id: str = None) -> List[Dict[str, Any]]:
        return self._repo_call(
            self._dataset_version_repo,
            "list_versions",
            workspace_id=workspace_id,
        )

    def create_asset_processing_job(self, **kwargs) -> Dict[str, Any]:
        return self._repo_call(
            self._asset_processing_job_repo,
            "create_job",
            write=True,
            **kwargs,
        )

    def claim_next_asset_processing_job(self, **kwargs) -> Dict[str, Any]:
        return self._repo_call(
            self._asset_processing_job_repo,
            "claim_next_job",
            write=True,
            **kwargs,
        )

    def recover_expired_asset_processing_jobs(self, **kwargs) -> Dict[str, Any]:
        return self._repo_call(
            self._asset_processing_job_repo,
            "recover_expired_jobs",
            write=True,
            **kwargs,
        )

    def heartbeat_asset_processing_job(self, **kwargs) -> Dict[str, Any]:
        return self._repo_call(
            self._asset_processing_job_repo,
            "heartbeat_job",
            write=True,
            **kwargs,
        )

    def complete_asset_processing_job(self, **kwargs) -> Dict[str, Any]:
        return self._repo_call(
            self._asset_processing_job_repo,
            "complete_job",
            write=True,
            **kwargs,
        )

    def fail_asset_processing_job(self, **kwargs) -> Dict[str, Any]:
        return self._repo_call(
            self._asset_processing_job_repo,
            "fail_job",
            write=True,
            **kwargs,
        )

    def retry_asset_processing_job(self, **kwargs) -> Dict[str, Any]:
        return self._repo_call(
            self._asset_processing_job_repo,
            "retry_job",
            write=True,
            **kwargs,
        )

    def get_asset_processing_job(self, job_id: str) -> Dict[str, Any]:
        return self._repo_call(
            self._asset_processing_job_repo,
            "get_job",
            job_id,
        )

    def list_asset_processing_jobs(self, **kwargs) -> List[Dict[str, Any]]:
        return self._repo_call(
            self._asset_processing_job_repo,
            "list_jobs",
            **kwargs,
        )

    def list_asset_processing_job_events(self, **kwargs) -> List[Dict[str, Any]]:
        return self._repo_call(
            self._asset_processing_job_event_repo,
            "list_events",
            **kwargs,
        )

    def summarize_asset_processing_jobs(self, **kwargs) -> Dict[str, Any]:
        return self._repo_call(
            self._asset_processing_summary_repo,
            "summarize_jobs",
            **kwargs,
        )

    def register_asset_processing_worker(self, **kwargs) -> Dict[str, Any]:
        return self._repo_call(
            self._asset_processing_worker_repo,
            "register_worker",
            write=True,
            **kwargs,
        )

    def heartbeat_asset_processing_worker(self, **kwargs) -> Dict[str, Any]:
        return self._repo_call(
            self._asset_processing_worker_repo,
            "heartbeat_worker",
            write=True,
            **kwargs,
        )

    def get_asset_processing_worker(self, worker_id: str, **kwargs) -> Dict[str, Any]:
        return self._repo_call(
            self._asset_processing_worker_repo,
            "get_worker",
            worker_id,
            **kwargs,
        )

    def list_asset_processing_workers(self, **kwargs) -> List[Dict[str, Any]]:
        return self._repo_call(
            self._asset_processing_worker_repo,
            "list_workers",
            **kwargs,
        )

    def create_storage_integrity_scan(
        self,
        *,
        trigger: str,
        source_revision: str,
    ) -> Dict[str, Any]:
        return self._repo_call(
            self._storage_integrity_repo,
            "create_scan",
            trigger=trigger,
            source_revision=source_revision,
            write=True,
        )

    def set_storage_integrity_execution_mode(
        self,
        scan_id: str,
        execution_mode: str,
    ) -> None:
        return self._repo_call(
            self._storage_integrity_repo,
            "set_execution_mode",
            scan_id,
            execution_mode,
            write=True,
        )

    def mark_storage_integrity_scan_running(
        self,
        scan_id: str,
        *,
        total_count: int,
    ) -> Dict[str, Any]:
        return self._repo_call(
            self._storage_integrity_repo,
            "mark_running",
            scan_id,
            total_count=total_count,
            write=True,
        )

    def save_storage_integrity_batch(
        self,
        scan_id: str,
        *,
        checks: List[Dict[str, Any]],
        processed_count: int,
        counts: Dict[str, int],
        breakdown: Dict[str, Dict[str, int]],
        cursor: Dict[str, Any],
    ) -> None:
        return self._repo_call(
            self._storage_integrity_repo,
            "save_batch",
            scan_id,
            checks=checks,
            processed_count=processed_count,
            counts=counts,
            breakdown=breakdown,
            cursor=cursor,
            write=True,
        )

    def complete_storage_integrity_scan(
        self,
        scan_id: str,
        *,
        counts: Dict[str, int],
        breakdown: Dict[str, Dict[str, int]],
        processed_count: int,
    ) -> Dict[str, Any]:
        return self._repo_call(
            self._storage_integrity_repo,
            "complete_scan",
            scan_id,
            counts=counts,
            breakdown=breakdown,
            processed_count=processed_count,
            write=True,
        )

    def fail_storage_integrity_scan(
        self,
        scan_id: str,
        error_message: str,
    ) -> Dict[str, Any]:
        return self._repo_call(
            self._storage_integrity_repo,
            "fail_scan",
            scan_id,
            error_message,
            write=True,
        )

    def interrupt_stale_storage_integrity_scans(self, *, cutoff) -> int:
        return self._repo_call(
            self._storage_integrity_repo,
            "interrupt_stale_scans",
            cutoff=cutoff,
            write=True,
        )

    def get_active_storage_integrity_scan(self) -> Dict[str, Any]:
        return self._repo_call(
            self._storage_integrity_repo,
            "get_active_scan",
        )

    def get_latest_storage_integrity_scan(self) -> Dict[str, Any]:
        return self._repo_call(
            self._storage_integrity_repo,
            "get_latest_scan",
        )

    def get_latest_completed_storage_integrity_scan(self) -> Dict[str, Any]:
        return self._repo_call(
            self._storage_integrity_repo,
            "get_latest_completed_scan",
        )

    def list_storage_integrity_issues(
        self,
        *,
        scan_id: str,
        limit: int,
    ) -> Dict[str, Any]:
        return self._repo_call(
            self._storage_integrity_repo,
            "list_issues",
            scan_id=scan_id,
            limit=limit,
        )

    def count_storage_integrity_sources(self, sources) -> int:
        return self._repo_call(
            self._storage_integrity_repo,
            "count_sources",
            sources,
        )

    def list_storage_integrity_source_refs(
        self,
        *,
        source: str,
        after,
        limit: int,
    ) -> List[Dict[str, Any]]:
        return self._repo_call(
            self._storage_integrity_repo,
            "list_source_refs",
            source=source,
            after=after,
            limit=limit,
        )

    def get_storage_integrity_source_revision(self, sources) -> str:
        return self._repo_call(
            self._storage_integrity_repo,
            "get_source_revision",
            sources,
        )

    def summarize_legacy_assets(self) -> Dict[str, Any]:
        return self._repo_call(
            self._storage_integrity_repo,
            "summarize_legacy_assets",
        )

    def recover_stale_processing_tasks(self, timeout_seconds: float, now=None) -> int:
        return self._repo_call(
            self._task_repo,
            "recover_stale_processing_tasks",
            timeout_seconds,
            now,
            write=True,
        )

    def delete_video_task(self, task_id: str) -> bool:
        return self._repo_call(self._task_repo, "delete_video_task", task_id, write=True)

    def upsert_crawler_session_profile(
        self,
        *,
        profile_id: str,
        label: str,
        allowed_domains: list[str],
        encrypted_state: bytes,
        source: str,
    ) -> Dict[str, Any]:
        return self._repo_call(
            self._crawler_session_repo,
            "upsert_profile",
            profile_id=profile_id,
            label=label,
            allowed_domains=allowed_domains,
            encrypted_state=encrypted_state,
            source=source,
            write=True,
        )

    def list_crawler_session_profiles(self) -> List[Dict[str, Any]]:
        return self._repo_call(self._crawler_session_repo, "list_profiles")

    def get_crawler_session_profile(self, profile_id: str) -> Dict[str, Any]:
        return self._repo_call(
            self._crawler_session_repo,
            "get_profile",
            profile_id,
        )

    def set_crawler_session_profile_enabled(
        self,
        profile_id: str,
        enabled: bool,
    ) -> Dict[str, Any]:
        return self._repo_call(
            self._crawler_session_repo,
            "set_enabled",
            profile_id,
            enabled,
            write=True,
        )

    def set_crawler_session_profile_verification(
        self,
        profile_id: str,
        status: str,
    ) -> Dict[str, Any]:
        return self._repo_call(
            self._crawler_session_repo,
            "set_verification_status",
            profile_id,
            status,
            write=True,
        )

    def delete_crawler_session_profile(self, profile_id: str) -> bool:
        return self._repo_call(
            self._crawler_session_repo,
            "delete_profile",
            profile_id,
            write=True,
        )

    def upsert_crawler_site_profile(
        self,
        *,
        profile_id: str,
        label: str,
        description: str,
        domain: str,
        config: dict,
        source: str = "preflight",
    ) -> Dict[str, Any]:
        return self._repo_call(
            self._crawler_site_profile_repo,
            "upsert_profile",
            profile_id=profile_id,
            label=label,
            description=description,
            domain=domain,
            config=config,
            source=source,
            write=True,
        )

    def list_crawler_site_profiles(self, include_disabled: bool = False) -> List[Dict[str, Any]]:
        return self._repo_call(
            self._crawler_site_profile_repo,
            "list_profiles",
            include_disabled=include_disabled,
        )

    def get_crawler_site_profile(self, profile_id: str) -> Dict[str, Any]:
        return self._repo_call(
            self._crawler_site_profile_repo,
            "get_profile",
            profile_id,
        )

    def set_crawler_site_profile_enabled(
        self,
        profile_id: str,
        enabled: bool,
    ) -> Dict[str, Any]:
        return self._repo_call(
            self._crawler_site_profile_repo,
            "set_enabled",
            profile_id,
            enabled,
            write=True,
        )

    def delete_crawler_site_profile(self, profile_id: str) -> bool:
        return self._repo_call(
            self._crawler_site_profile_repo,
            "delete_profile",
            profile_id,
            write=True,
        )

    def create_crawler_job(
        self,
        *,
        media_type: str,
        target_url: str,
        request_options: dict | None = None,
        source_governance: dict | None = None,
        status: str = "running",
        stage: str = "queued",
        message: str = "Crawler job accepted.",
        max_attempts: int = 1,
    ) -> Dict[str, Any]:
        return self._repo_call(
            self._crawler_job_repo,
            "create_job",
            media_type=media_type,
            target_url=target_url,
            request_options=request_options,
            source_governance=source_governance,
            status=status,
            stage=stage,
            message=message,
            max_attempts=max_attempts,
            write=True,
        )

    def update_crawler_job(
        self,
        job_id: str,
        *,
        status: str,
        stage: str | None = None,
        message: str | None = None,
        saved_count: int | None = None,
        imported_count: int | None = None,
        diagnostics: dict | None = None,
        manifest_path: str | None = None,
        attempt_count: int | None = None,
        max_attempts: int | None = None,
        next_attempt_at=None,
        clear_next_attempt_at: bool = False,
        completed: bool = False,
    ) -> Dict[str, Any]:
        return self._repo_call(
            self._crawler_job_repo,
            "update_job",
            job_id,
            status=status,
            stage=stage,
            message=message,
            saved_count=saved_count,
            imported_count=imported_count,
            diagnostics=diagnostics,
            manifest_path=manifest_path,
            attempt_count=attempt_count,
            max_attempts=max_attempts,
            next_attempt_at=next_attempt_at,
            clear_next_attempt_at=clear_next_attempt_at,
            completed=completed,
            write=True,
        )

    def record_crawler_job_failure_with_retry(
        self,
        job_id: str,
        *,
        message: str,
        stage: str,
        max_attempts: int,
        retry_delay_seconds: float,
    ) -> Dict[str, Any]:
        return self._repo_call(
            self._crawler_job_repo,
            "record_failure_with_retry",
            job_id,
            message=message,
            stage=stage,
            max_attempts=max_attempts,
            retry_delay_seconds=retry_delay_seconds,
            write=True,
        )

    def requeue_crawler_jobs(
        self,
        job_ids: list[str],
        *,
        max_attempts: int,
    ) -> Dict[str, Any]:
        return self._repo_call(
            self._crawler_job_repo,
            "requeue_jobs",
            job_ids,
            max_attempts=max_attempts,
            write=True,
        )

    def get_crawler_job(self, job_id: str) -> Dict[str, Any]:
        return self._repo_call(self._crawler_job_repo, "get_job", job_id)

    def cancel_crawler_job(self, job_id: str) -> Dict[str, Any]:
        return self._repo_call(
            self._crawler_job_repo,
            "cancel_job",
            job_id,
            write=True,
        )

    def defer_queued_crawler_jobs_for_host(
        self,
        host: str,
        *,
        next_attempt_at,
        exclude_job_id: str | None = None,
    ) -> int:
        return self._repo_call(
            self._crawler_job_repo,
            "defer_queued_jobs_for_host",
            host,
            next_attempt_at=next_attempt_at,
            exclude_job_id=exclude_job_id,
            write=True,
        )

    def claim_next_queued_crawler_job(
        self,
        *,
        media_type: str | None = None,
        batch_id: str | None = None,
    ) -> Dict[str, Any]:
        return self._repo_call(
            self._crawler_job_repo,
            "claim_next_queued_job",
            media_type=media_type,
            batch_id=batch_id,
            write=True,
        )

    def list_crawler_jobs(
        self,
        *,
        limit: int = 20,
        media_type: str | None = None,
        status: str | None = None,
    ) -> List[Dict[str, Any]]:
        return self._repo_call(
            self._crawler_job_repo,
            "list_jobs",
            limit=limit,
            media_type=media_type,
            status=status,
        )
