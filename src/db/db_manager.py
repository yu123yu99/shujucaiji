import os
import json
import logging
import random
import time
import threading
from typing import List, Dict, Any
from sqlalchemy import create_engine, event
from sqlalchemy.engine import URL
from sqlalchemy.orm import sessionmaker, scoped_session
from sqlalchemy.exc import OperationalError

from src.config.config_manager import ConfigManager
from src.db.repositories.system_status_repo import SystemStatusRepository
from src.db.repositories.image_repo import ImageRepository
from src.db.repositories.annotation_repo import AnnotationRepository
from src.db.repositories.task_repo import TaskRepository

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

                if db_type == "postgresql":
                    db_url = URL.create(
                        "postgresql",
                        username=user,
                        password=password,
                        host=host,
                        port=port,
                        database=db_name,
                    )
                else:
                    db_url = URL.create(
                        "mysql+pymysql",
                        username=user,
                        password=password,
                        host=host,
                        port=port,
                        database=db_name,
                    )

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
            db_url = f"sqlite:///{os.path.abspath(self.db_path)}"
            sqlite_timeout = float(self.config.get("database.sqlite_timeout", 30.0))
            self.engine = create_engine(
                db_url,
                connect_args={"timeout": sqlite_timeout},
                echo=False
            )

        # 注册 SQLite 特有的 WAL 模式设置事件
        if db_type == "sqlite":
            @event.listens_for(self.engine, "connect")
            def set_sqlite_pragma(dbapi_connection, connection_record):
                cursor = dbapi_connection.cursor()
                try:
                    journal_mode = self.config.get("database.journal_mode", "WAL")
                    cursor.execute(f"PRAGMA journal_mode={journal_mode};")
                except Exception as e:
                    logger.warning("Failed to enable WAL mode in SQLAlchemy connect: %s", e)
                cursor.close()

        # 动态扫描声明并创建所有数据表
        from src.db.models import Base
        Base.metadata.create_all(self.engine)

        # 自动迁移：使用 SQLAlchemy Inspector 确保在 SQLite、PostgreSQL、MySQL 下都是完全中立且兼容的
        try:
            from sqlalchemy import inspect, text
            inspector = inspect(self.engine)

            # 检测 images 表的列
            img_columns = [col["name"] for col in inspector.get_columns("images")]

            with self.engine.connect() as conn:
                if "locked_by" not in img_columns:
                    conn.execute(text("ALTER TABLE images ADD COLUMN locked_by VARCHAR(100) NULL"))
                    logger.info("DB migration added column locked_by to images table.")
                if "locked_at" not in img_columns:
                    dt_type = "TIMESTAMP" if db_type == "postgresql" else "DATETIME"
                    conn.execute(text(f"ALTER TABLE images ADD COLUMN locked_at {dt_type} NULL"))
                    logger.info("DB migration added column locked_at to images table.")
                if "uncertainty_score" not in img_columns:
                    conn.execute(text("ALTER TABLE images ADD COLUMN uncertainty_score FLOAT DEFAULT 0.0 NULL"))
                    logger.info("DB migration added column uncertainty_score to images table.")
                if "calibration_params" not in img_columns:
                    conn.execute(text("ALTER TABLE images ADD COLUMN calibration_params TEXT NULL"))
                    logger.info("DB migration added column calibration_params to images table.")

                # 检测 annotations 表的列
                ann_columns = [col["name"] for col in inspector.get_columns("annotations")]
                if "version" not in ann_columns:
                    conn.execute(text("ALTER TABLE annotations ADD COLUMN version INTEGER DEFAULT 1 NOT NULL"))
                    logger.info("DB migration added column version to annotations table.")
                if "confidence" not in ann_columns:
                    conn.execute(text("ALTER TABLE annotations ADD COLUMN confidence FLOAT DEFAULT 1.0 NULL"))
                    logger.info("DB migration added column confidence to annotations table.")

                conn.commit()
        except Exception as migration_err:
            logger.warning("Auto DB migration failed: %s", migration_err)

        from src.db.schema_manager import ensure_declared_indexes
        ensure_declared_indexes(self.engine)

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
        self._task_repo = TaskRepository(self)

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

    def __getattr__(self, name: str) -> Any:
        """
        动态属性与方法转发代理，符合 SOLID 开闭原则与 DRY 规范。
        当调用非原生方法时，自动检索子业务仓储（Repositories），并按需对写操作施加锁保护与指数退避。
        """
        # 兼容性别名转换映射
        if name == "get_all_hashes":
            return self._image_repo.get_all_active_hashes

        # 具体底层职责仓库检索列表
        repos = [
            getattr(self, "_sys_repo", None),
            getattr(self, "_image_repo", None),
            getattr(self, "_ann_repo", None),
            getattr(self, "_task_repo", None),
            getattr(self, "dedup_service", None)
        ]

        for repo in repos:
            if repo and hasattr(repo, name):
                attr = getattr(repo, name)
                if callable(attr):
                    # 动态检测是否为写入事务方法。若是，且底层数据库当前激活 SQLite，则加上物理排他锁防护
                    write_keywords = ["add", "save", "update", "delete", "rollback", "lock", "unlock", "set_system_status"]
                    is_write_op = any(kw in name.lower() for kw in write_keywords)
                    if is_write_op and getattr(self, "_last_db_type", "sqlite") == "sqlite":
                        return retry_on_db_locked()(attr)
                    return attr
                return attr

        raise AttributeError(f"'{self.__class__.__name__}' object has no attribute '{name}'")
