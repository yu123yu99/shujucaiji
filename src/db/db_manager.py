import os
import json
from typing import List, Dict, Any
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker, scoped_session
from src.config.config_manager import ConfigManager
import time
import random
from sqlalchemy.exc import OperationalError

def retry_on_db_locked():
    """
    SQLite 写锁自适应指数退避重试装饰器。
    所有参数在运行时从 ConfigManager 单例读取，防御高并发写锁定，不作硬编码。
    """
    def decorator(func):
        def wrapper(*args, **kwargs):
            from src.config.config_manager import ConfigManager
            config = ConfigManager()
            max_retries = int(config.get("database.max_retries", 5))
            initial_delay = float(config.get("database.retry_delay_seconds", 0.1))
            backoff_factor = 2.0
            
            delay = initial_delay
            last_err = None
            for attempt in range(max_retries):
                try:
                    return func(*args, **kwargs)
                except OperationalError as e:
                    if "database is locked" in str(e).lower():
                        last_err = e
                        sleep_time = delay + random.uniform(0, 0.05)
                        time.sleep(sleep_time)
                        delay *= backoff_factor
                        continue
                    raise e
            print(f"Database write failed after {max_retries} attempts: {last_err}")
            raise last_err
        return wrapper
    return decorator

class DBManager:
    """
    基于 SQLAlchemy ORM 实现的数据库管理模块。
    提供项目、图片及标注信息的存储与查询。
    数据库路径及存储参数均从 ConfigManager 动态获取。
    支持 WAL 模式与连接超时配置，实现高效率的多进程并发。
    完全向后兼容原有原生 sqlite3 的接口。
    """
    
    def __init__(self, config_manager: ConfigManager):
        self.config = config_manager
        self.db_path = self.config.get("database.sqlite_path", "data/database.db")
        
        # 确保数据库所在的文件夹存在
        os.makedirs(os.path.dirname(self.db_path), exist_ok=True)
        
        # 1. 实例化 SQLAlchemy 引擎 (完全读取自配置，严禁硬编码)
        db_type = self.config.get("database.db_type", "sqlite")
        
        if db_type in ("postgresql", "mysql"):
            pool_size = int(self.config.get("database.pool_size", 10))
            max_overflow = int(self.config.get("database.max_overflow", 20))
            pool_recycle = int(self.config.get("database.pool_recycle", 1800))
            pool_timeout = float(self.config.get("database.pool_timeout", 30.0))
            pool_pre_ping = bool(self.config.get("database.pool_pre_ping", True))
            
            host = self.config.get("database.host", "127.0.0.1")
            port = int(self.config.get("database.port", 5432 if db_type == "postgresql" else 3306))
            user = self.config.get("database.user", "postgres")
            password = self.config.get("database.password", "password")
            db_name = self.config.get("database.name", "shujucaiji")
            
            if db_type == "postgresql":
                db_url = f"postgresql://{user}:{password}@{host}:{port}/{db_name}"
            else:
                db_url = f"mysql+pymysql://{user}:{password}@{host}:{port}/{db_name}"
                
            self.engine = create_engine(
                db_url,
                pool_size=pool_size,
                max_overflow=max_overflow,
                pool_recycle=pool_recycle,
                pool_timeout=pool_timeout,
                pool_pre_ping=pool_pre_ping,
                echo=False
            )
        else:
            # 默认 SQLite 引擎配置
            db_url = f"sqlite:///{os.path.abspath(self.db_path)}"
            sqlite_timeout = float(self.config.get("database.sqlite_timeout", 30.0))
            self.engine = create_engine(
                db_url, 
                connect_args={"timeout": sqlite_timeout},
                echo=False
            )
        
        # 2. 注册 SQLite 特有的 WAL 模式设置事件（非 SQLite 时自动绕过）
        if db_type == "sqlite":
            @event.listens_for(self.engine, "connect")
            def set_sqlite_pragma(dbapi_connection, connection_record):
                cursor = dbapi_connection.cursor()
                try:
                    journal_mode = self.config.get("database.journal_mode", "WAL")
                    cursor.execute(f"PRAGMA journal_mode={journal_mode};")
                except Exception as e:
                    print(f"Warning: Failed to enable WAL mode in SQLAlchemy connect: {e}")
                cursor.close()
            
        # 3. 动态扫描声明并创建所有数据表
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
                    print("[DB Migration] Successfully added column locked_by to images table.")
                if "locked_at" not in img_columns:
                    dt_type = "TIMESTAMP" if db_type == "postgresql" else "DATETIME"
                    conn.execute(text(f"ALTER TABLE images ADD COLUMN locked_at {dt_type} NULL"))
                    print("[DB Migration] Successfully added column locked_at to images table.")
                if "uncertainty_score" not in img_columns:
                    conn.execute(text("ALTER TABLE images ADD COLUMN uncertainty_score FLOAT DEFAULT 0.0 NULL"))
                    print("[DB Migration] Successfully added column uncertainty_score to images table.")
                
                # 检测 annotations 表的列
                ann_columns = [col["name"] for col in inspector.get_columns("annotations")]
                if "version" not in ann_columns:
                    conn.execute(text("ALTER TABLE annotations ADD COLUMN version INTEGER DEFAULT 1 NOT NULL"))
                    print("[DB Migration] Successfully added column version to annotations table.")
                if "confidence" not in ann_columns:
                    conn.execute(text("ALTER TABLE annotations ADD COLUMN confidence FLOAT DEFAULT 1.0 NULL"))
                    print("[DB Migration] Successfully added column confidence to annotations table.")
                
                conn.commit()
        except Exception as migration_err:
            print(f"Warning: Auto DB migration failed: {migration_err}")
            
        # 4. 创建线程安全的 Session 代理
        self.session_factory = sessionmaker(bind=self.engine)
        self.Session = scoped_session(self.session_factory)
        
        # 共享内存同步句柄
        self.shm_syncer = None
        try:
            from src.db.shared_memory_syncer import SharedMemorySyncer
            self.shm_syncer = SharedMemorySyncer(self.config)
        except Exception as shm_init_err:
            print(f"Warning: SharedMemorySyncer initialization skipped: {shm_init_err}")
            
        # [SOLID 模块化解耦重构] 实例化独立的去重服务组件，解决单一职责偏离
        from src.db.deduplication_service import DeduplicationService
        self.dedup_service = DeduplicationService(self)
        self.dedup_service.init_bk_tree()
        
        self._start_redis_listener()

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

    from contextlib import contextmanager
    @contextmanager
    def session_scope(self):
        """
        提供一个用于数据库事务处理的线程安全 Scope 上下文管理器。
        接管所有数据库 CRUD 事务，强制确保任何异常下物理连接无条件 rollback 并 close 归还连接池，防止连接泄漏。
        """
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
        """启动后台线程监听 Redis 的 BK-Tree 同步事件，解决多 Worker 进程下缓存不一致问题"""
        from src.config.redis_client import get_redis_client
        r = get_redis_client()
        if r is None:
            return
            
        def listener():
            import json
            try:
                pubsub = r.pubsub()
                pubsub.subscribe("shujucaiji:bktree_sync")
                print("Redis BK-Tree synchronization listener thread started.")
                for message in pubsub.listen():
                    if message['type'] == 'message':
                        try:
                            data = json.loads(message['data'].decode('utf-8'))
                            image_id = data.get("image_id")
                            image_hash = data.get("image_hash")
                            if self.bk_tree is not None and image_hash and image_id:
                                try:
                                    self.bk_tree.insert(image_hash, image_id)
                                except Exception:
                                    pass  # 忽略已存在的节点
                        except Exception as ex:
                            print(f"Error parsing BK-Tree sync pubsub message: {ex}")
            except Exception as e:
                print(f"Warning: Redis BK-Tree sync listener thread exited: {e}")
                
        import threading
        t = threading.Thread(target=listener, daemon=True)
        t.start()

    def _init_bk_tree(self) -> None:
        """
        [SOLID 转发] 转发初始化请求到 DeduplicationService 去重服务
        """
        self.dedup_service.init_bk_tree()

    @retry_on_db_locked()
    def set_system_status(self, key: str, value: str) -> None:
        """保存全局共享的系统配置或任务状态"""
        with self.session_scope() as session:
            from src.db.models import SystemStatusModel
            status = session.get(SystemStatusModel, key)
            if status:
                status.value = value
            else:
                new_status = SystemStatusModel(key=key, value=value)
                session.add(new_status)

    def get_system_status(self, key: str) -> Any:
        """获取全局共享的系统配置或任务状态"""
        session = self.Session()
        try:
            from src.db.models import SystemStatusModel
            status = session.get(SystemStatusModel, key)
            if status:
                return status.value
            return None
        finally:
            self.Session.remove()

    def get_all_celery_workers(self) -> List[Dict[str, Any]]:
        """获取所有已注册的 Celery Worker 状态记录"""
        session = self.Session()
        try:
            from src.db.models import SystemStatusModel
            rows = session.query(SystemStatusModel).filter(
                SystemStatusModel.key.like("celery_worker_status:%")
            ).all()
            
            workers = []
            for r in rows:
                worker_name = r.key.split(":", 1)[1]
                workers.append({
                    "name": worker_name,
                    "status": r.value,
                    "updated_at": r.updated_at
                })
            return workers
        finally:
            self.Session.remove()

    @retry_on_db_locked()
    def delete_system_status(self, key: str) -> bool:
        """物理删除某个全局状态键值对"""
        session = self.Session()
        try:
            from src.db.models import SystemStatusModel
            status = session.get(SystemStatusModel, key)
            if status:
                session.delete(status)
                session.commit()
                return True
            return False
        except Exception as e:
            session.rollback()
            print(f"Error deleting system status key {key}: {e}")
            return False
        finally:
            self.Session.remove()

    @retry_on_db_locked()
    def add_image(self, filename: str, local_path: str) -> int:
        """添加图片记录，如已存在则忽略"""
        with self.session_scope() as session:
            from src.db.models import ImageModel
            abs_path = os.path.abspath(local_path)
            # 通过本地绝对路径查找是否已存在
            img = session.query(ImageModel).filter_by(local_path=abs_path).first()
            if img:
                return img.id
                
            new_img = ImageModel(filename=filename, local_path=abs_path)
            session.add(new_img)
            session.flush()
            return new_img.id

    def get_all_images(self) -> List[Dict[str, Any]]:
        """获取所有图片列表"""
        session = self.Session()
        try:
            from src.db.models import ImageModel
            rows = session.query(ImageModel).order_by(ImageModel.id.desc()).all()
            return [{
                "id": r.id,
                "filename": r.filename,
                "local_path": r.local_path,
                "status": r.status,
                "image_hash": r.image_hash,
                "created_at": r.created_at.strftime('%Y-%m-%d %H:%M:%S') if r.created_at else "",
                "locked_by": r.locked_by,
                "locked_at": r.locked_at.strftime('%Y-%m-%d %H:%M:%S') if r.locked_at else ""
            } for r in rows]
        finally:
            self.Session.remove()

    def get_image_by_id(self, image_id: int) -> Dict[str, Any]:
        """获取单张图片信息"""
        session = self.Session()
        try:
            from src.db.models import ImageModel
            r = session.get(ImageModel, image_id)
            if r:
                return {
                    "id": r.id,
                    "filename": r.filename,
                    "local_path": r.local_path,
                    "status": r.status,
                    "image_hash": r.image_hash,
                    "created_at": r.created_at.strftime('%Y-%m-%d %H:%M:%S') if r.created_at else "",
                    "locked_by": r.locked_by,
                    "locked_at": r.locked_at.strftime('%Y-%m-%d %H:%M:%S') if r.locked_at else ""
                }
            return {}
        finally:
            self.Session.remove()

    def get_annotations_for_image(self, image_id: int) -> List[Dict[str, Any]]:
        """获取某张图片的所有标注记录 (默认返回最新的最大版本号)"""
        session = self.Session()
        try:
            from src.db.models import AnnotationModel
            
            from sqlalchemy import func
            subquery = session.query(func.max(AnnotationModel.version)).filter_by(image_id=image_id).scalar_subquery()
            
            rows = session.query(AnnotationModel).filter(
                AnnotationModel.image_id == image_id,
                AnnotationModel.version == subquery
            ).all()
            
            results = []
            for r in rows:
                item = {
                    "id": r.id,
                    "image_id": r.image_id,
                    "annotation_type": r.annotation_type,
                    "label": r.label,
                    "box": None,
                    "polygon": None,
                    "is_ai_prelabeled": r.is_ai_prelabeled,
                    "confidence": r.confidence,
                    "version": r.version
                }
                # 反序列化 box 坐标
                if r.box:
                    item["box"] = json.loads(r.box)
                # 反序列化 polygon 坐标
                if r.polygon:
                    item["polygon"] = json.loads(r.polygon)
                results.append(item)
            return results
        finally:
            self.Session.remove()

    @retry_on_db_locked()
    def save_annotations(self, image_id: int, annotation_type: str, ann_list: List[Dict[str, Any]]) -> None:
        """
        保存某张图片的全部标注，版本控制增量保存。
        """
        session = self.Session()
        try:
            from src.db.models import AnnotationModel, ImageModel
            from sqlalchemy import func
            db_type = self.config.get("database.db_type", "sqlite")
            
            # 1. 率先对 ImageModel 进行行级锁锁定，防死锁和并发版本冲突
            img_query = session.query(ImageModel).filter_by(id=image_id)
            if db_type in ("postgresql", "mysql"):
                img_query = img_query.with_for_update()
            img = img_query.first()
            
            # 2. 查找当前已有的最大版本号
            max_v = session.query(func.max(AnnotationModel.version)).filter_by(
                image_id=image_id, annotation_type=annotation_type
            ).scalar()
            next_version = (max_v or 0) + 1
            
            # 3. 写入新标注
            for ann in ann_list:
                box_str = json.dumps(ann.get("box")) if ann.get("box") else None
                polygon_str = json.dumps(ann.get("polygon")) if ann.get("polygon") else None
                is_ai = 1 if ann.get("is_ai") else 0
                confidence = float(ann.get("confidence", 1.0))
                
                new_ann = AnnotationModel(
                    image_id=image_id,
                    annotation_type=annotation_type,
                    label=ann["label"],
                    box=box_str,
                    polygon=polygon_str,
                    is_ai_prelabeled=is_ai,
                    confidence=confidence,
                    version=next_version
                )
                session.add(new_ann)
                
            session.flush()
            
            # 4. 更新图片状态为已标注
            cnt = session.query(AnnotationModel).filter_by(image_id=image_id, version=next_version).count()
            status = "labeled" if cnt > 0 else "unlabeled"
            if img:
                img.status = status
            session.commit()
        except Exception as e:
            session.rollback()
            print(f"Error saving annotations to DB: {e}")
        finally:
            self.Session.remove()

    @retry_on_db_locked()
    def update_image_status(self, image_id: int, status: str) -> None:
        """更新图片状态"""
        session = self.Session()
        try:
            from src.db.models import ImageModel
            db_type = self.config.get("database.db_type", "sqlite")
            query = session.query(ImageModel).filter(ImageModel.id == image_id)
            if db_type in ("postgresql", "mysql"):
                img = query.with_for_update().first()
            else:
                img = query.first()
            if img:
                img.status = status
                session.commit()
        except Exception as e:
            session.rollback()
            print(f"Error updating image status: {e}")
        finally:
            self.Session.remove()

    @retry_on_db_locked()
    def delete_image(self, image_id: int) -> bool:
        """物理删除图片数据库记录及文件"""
        session = self.Session()
        try:
            from src.db.models import ImageModel
            img = session.get(ImageModel, image_id)
            if not img:
                return False
                
            path = img.local_path
            # 删除实际磁盘文件
            if os.path.exists(path):
                try:
                    os.remove(path)
                except Exception as e:
                    print(f"Error removing physical file {path}: {e}")
                    
            # 级联删除数据库记录
            session.delete(img)
            session.commit()
            return True
        except Exception as e:
            session.rollback()
            print(f"Error deleting image from DB: {e}")
            return False
        finally:
            self.Session.remove()

    def get_labeled_dataset(self, annotation_type: str) -> List[Dict[str, Any]]:
        """
        获取用于模型微调的已标注数据集。
        """
        session = self.Session()
        try:
            from src.db.models import ImageModel, AnnotationModel
            # 联合查询图片本地路径与对应标注
            query = session.query(
                ImageModel.local_path,
                AnnotationModel.label,
                AnnotationModel.box,
                AnnotationModel.polygon
            ).join(
                AnnotationModel, ImageModel.id == AnnotationModel.image_id
            ).filter(
                ImageModel.status == 'labeled',
                AnnotationModel.annotation_type == annotation_type
            )
            
            rows = query.all()
            return [{
                "local_path": r.local_path,
                "label": r.label,
                "box": r.box,
                "polygon": r.polygon
            } for r in rows]
        finally:
            self.Session.remove()

    @retry_on_db_locked()
    def update_image_hash(self, image_id: int, image_hash: str) -> None:
        """更新图片的特征哈希指纹，并同步内存全局 BK-Tree 缓存"""
        session = self.Session()
        try:
            from src.db.models import ImageModel
            db_type = self.config.get("database.db_type", "sqlite")
            query = session.query(ImageModel).filter(ImageModel.id == image_id)
            if db_type in ("postgresql", "mysql"):
                img = query.with_for_update().first()
            else:
                img = query.first()
            if img:
                img.image_hash = image_hash
                session.commit()
                
            # 同步写入内存缓存
            if self.bk_tree is not None and image_hash:
                try:
                    self.bk_tree.insert(image_hash, image_id)
                except Exception as e:
                    print(f"Error syncing new hash to global BK-Tree: {e}")
                    
            # 增量向 Redis 广播同步特征指纹，以防 Uvicorn 多 Worker 状态下的进程内存不一致
            from src.config.redis_client import get_redis_client
            import json
            r = get_redis_client()
            if r is not None and image_hash:
                try:
                    r.publish("shujucaiji:bktree_sync", json.dumps({"image_id": image_id, "image_hash": image_hash}))
                except Exception as e:
                    print(f"Warning: Failed to publish BK-Tree sync to Redis: {e}")
            else:
                # Redis 不可用时，优雅退避到共享内存实现进程间秒级同步
                if self.shm_syncer and image_hash:
                    self.shm_syncer.push_record(image_id, image_hash)
        except Exception as e:
            session.rollback()
            print(f"Error updating image hash in DB: {e}")
        finally:
            self.Session.remove()

    def get_all_active_hashes(self) -> List[Dict[str, Any]]:
        """获取所有存活（非废弃）且已有特征哈希的图片哈希指纹记录"""
        session = self.Session()
        try:
            from src.db.models import ImageModel
            rows = session.query(ImageModel).filter(
                ImageModel.status != 'discarded',
                ImageModel.image_hash.isnot(None)
            ).all()
            return [{
                "id": r.id,
                "image_hash": r.image_hash,
                "local_path": r.local_path
            } for r in rows]
        finally:
            self.Session.remove()

    def get_active_hashes_after_id(self, after_id: int) -> List[Dict[str, Any]]:
        """获取所有主键 id 大于指定 id 且存活的图片哈希指纹"""
        session = self.Session()
        try:
            from src.db.models import ImageModel
            rows = session.query(ImageModel).filter(
                ImageModel.status != 'discarded',
                ImageModel.image_hash.isnot(None),
                ImageModel.id > after_id
            ).all()
            return [{
                "id": r.id,
                "image_hash": r.image_hash,
                "local_path": r.local_path
            } for r in rows]
        finally:
            self.Session.remove()

    @retry_on_db_locked()
    def save_annotations_batch(self, batch_data: List[Dict[str, Any]]) -> None:
        """
        批量保存多个图片的标注，所有操作聚合在单次 ORM 事务中执行，引入版本控制。
        """
        if not batch_data:
            return
            
        session = self.Session()
        try:
            from src.db.models import AnnotationModel, ImageModel
            from sqlalchemy import func
            db_type = self.config.get("database.db_type", "sqlite")
            
            # 1. 对所有要处理的 image_id 进行去重并升序排序，以一致的顺序获取行级锁，彻底防御死锁
            image_ids = sorted(list(set(item["image_id"] for item in batch_data)))
            if db_type in ("postgresql", "mysql") and image_ids:
                session.query(ImageModel).filter(ImageModel.id.in_(image_ids)).with_for_update().all()
                
            for item in batch_data:
                image_id = item["image_id"]
                ann_type = item["annotation_type"]
                ann_list = item["annotations"]
                
                # 查找最大版本号
                max_v = session.query(func.max(AnnotationModel.version)).filter_by(
                    image_id=image_id, annotation_type=ann_type
                ).scalar()
                next_version = (max_v or 0) + 1
                
                # 2. 写入新标注
                for ann in ann_list:
                    box_str = json.dumps(ann.get("box")) if ann.get("box") else None
                    polygon_str = json.dumps(ann.get("polygon")) if ann.get("polygon") else None
                    is_ai = 1 if ann.get("is_ai") else 0
                    confidence = float(ann.get("confidence", 1.0))
                    
                    new_ann = AnnotationModel(
                        image_id=image_id,
                        annotation_type=ann_type,
                        label=ann["label"],
                        box=box_str,
                        polygon=polygon_str,
                        is_ai_prelabeled=is_ai,
                        confidence=confidence,
                        version=next_version
                    )
                    session.add(new_ann)
                    
                # 3. 动态更新对应图片状态
                session.flush()  # 刷入内存以统计 count
                cnt = session.query(AnnotationModel).filter_by(image_id=image_id, version=next_version).count()
                status = "labeled" if cnt > 0 else "unlabeled"
                img = session.get(ImageModel, image_id)
                if img:
                    img.status = status
                    
            session.commit()
        except Exception as e:
            session.rollback()
            print(f"Error saving batch annotations to DB: {e}")
        finally:
            self.Session.remove()

    def get_annotation_history(self, image_id: int, annotation_type: str) -> List[Dict[str, Any]]:
        """获取某张图片某个标注类型的所有版本列表"""
        session = self.Session()
        try:
            from src.db.models import AnnotationModel
            rows = session.query(AnnotationModel).filter_by(
                image_id=image_id, annotation_type=annotation_type
            ).order_by(AnnotationModel.version.desc(), AnnotationModel.id.asc()).all()
            
            # 按 version 分组
            version_map = {}
            for r in rows:
                v = r.version
                if v not in version_map:
                    version_map[v] = {
                        "version": v,
                        "updated_at": r.updated_at.strftime('%Y-%m-%d %H:%M:%S') if r.updated_at else "",
                        "annotations": []
                    }
                item = {
                    "id": r.id,
                    "label": r.label,
                    "box": json.loads(r.box) if r.box else None,
                    "polygon": json.loads(r.polygon) if r.polygon else None,
                    "is_ai": bool(r.is_ai_prelabeled),
                    "confidence": r.confidence
                }
                version_map[v]["annotations"].append(item)
            return list(version_map.values())
        finally:
            self.Session.remove()

    @retry_on_db_locked()
    def rollback_annotation_version(self, image_id: int, annotation_type: str, target_version: int) -> bool:
        """回滚（通过复制指定版本的标注作为新的最大版本写入）"""
        session = self.Session()
        try:
            from src.db.models import AnnotationModel, ImageModel
            # 1. 查找目标版本的标注
            target_rows = session.query(AnnotationModel).filter_by(
                image_id=image_id, annotation_type=annotation_type, version=target_version
            ).all()
            if not target_rows:
                return False
                
            # 2. 查找最大版本号，准备写入 V_max + 1
            from sqlalchemy import func
            max_v = session.query(func.max(AnnotationModel.version)).filter_by(
                image_id=image_id, annotation_type=annotation_type
            ).scalar()
            next_version = (max_v or 0) + 1
            
            for row in target_rows:
                new_ann = AnnotationModel(
                    image_id=image_id,
                    annotation_type=annotation_type,
                    label=row.label,
                    box=row.box,
                    polygon=row.polygon,
                    is_ai_prelabeled=row.is_ai_prelabeled,
                    confidence=row.confidence,
                    version=next_version
                )
                session.add(new_ann)
            session.commit()
            
            # 更新图片状态
            status = "labeled" if len(target_rows) > 0 else "unlabeled"
            img = session.get(ImageModel, image_id)
            if img:
                img.status = status
            session.commit()
            return True
        except Exception as e:
            session.rollback()
            print(f"Error rolling back annotation version: {e}")
            return False
        finally:
            self.Session.remove()

    @property
    def last_sync_time(self):
        return self.dedup_service.last_sync_time

    @last_sync_time.setter
    def last_sync_time(self, value):
        self.dedup_service.last_sync_time = value

    def sync_bk_tree(self, force: bool = False) -> None:
        """
        [SOLID 转发] 增量同步数据库与共享内存中的新指纹到全局 BK-Tree 内存缓存
        """
        self.dedup_service.sync_bk_tree(force=force)

    def get_all_labels(self, annotation_type: str) -> List[str]:
        """
        查询并获取所有已标注数据中该任务类型的非重复类别标签列表。
        """
        session = self.Session()
        try:
            from src.db.models import ImageModel, AnnotationModel
            query = session.query(
                AnnotationModel.label
            ).join(
                ImageModel, ImageModel.id == AnnotationModel.image_id
            ).filter(
                ImageModel.status == 'labeled',
                AnnotationModel.annotation_type == annotation_type
            ).distinct()
            
            rows = query.all()
            return [r[0] for r in rows if r[0]]
        finally:
            self.Session.remove()

    @retry_on_db_locked()
    def add_video_task(self, task_id: str, video_path: str) -> None:
        """记录视频处理任务入库"""
        session = self.Session()
        try:
            from src.db.models import VideoTaskModel
            task = session.query(VideoTaskModel).filter_by(task_id=task_id).first()
            if not task:
                new_task = VideoTaskModel(task_id=task_id, video_path=video_path, status='processing', progress=0)
                session.add(new_task)
                session.commit()
        except Exception as e:
            session.rollback()
            print(f"Error adding video task {task_id} to DB: {e}")
        finally:
            self.Session.remove()

    @retry_on_db_locked()
    def update_video_task(self, task_id: str, status: str, progress: float, message: str, processed_path: str = None) -> None:
        """更新视频处理任务状态"""
        session = self.Session()
        try:
            from src.db.models import VideoTaskModel
            task = session.query(VideoTaskModel).filter_by(task_id=task_id).first()
            if task:
                task.status = status
                task.progress = int(progress)
                task.message = message
                if processed_path:
                    task.processed_video_path = processed_path
                session.commit()
        except Exception as e:
            session.rollback()
            print(f"Error updating video task {task_id} in DB: {e}")
        finally:
            self.Session.remove()

    def get_video_task_by_id(self, task_id: str) -> Dict[str, Any]:
        """获取单个视频任务信息"""
        session = self.Session()
        try:
            from src.db.models import VideoTaskModel
            r = session.query(VideoTaskModel).filter_by(task_id=task_id).first()
            if r:
                return {
                    "task_id": r.task_id,
                    "video_path": r.video_path,
                    "processed_video_path": r.processed_video_path,
                    "status": r.status,
                    "progress": r.progress,
                    "message": r.message,
                    "created_at": r.created_at.strftime('%Y-%m-%d %H:%M:%S') if r.created_at else ""
                }
            return {}
        finally:
            self.Session.remove()

    def get_all_video_tasks(self) -> List[Dict[str, Any]]:
        """获取所有视频任务列表"""
        session = self.Session()
        try:
            from src.db.models import VideoTaskModel
            rows = session.query(VideoTaskModel).order_by(VideoTaskModel.id.desc()).all()
            return [{
                "task_id": r.task_id,
                "video_path": r.video_path,
                "processed_video_path": r.processed_video_path,
                "status": r.status,
                "progress": r.progress,
                "message": r.message,
                "created_at": r.created_at.strftime('%Y-%m-%d %H:%M:%S') if r.created_at else ""
            } for r in rows]
        finally:
            self.Session.remove()

    @retry_on_db_locked()
    def delete_video_task(self, task_id: str) -> bool:
        """物理删除视频任务记录"""
        session = self.Session()
        try:
            from src.db.models import VideoTaskModel
            task = session.query(VideoTaskModel).filter_by(task_id=task_id).first()
            if not task:
                return False
            session.delete(task)
            session.commit()
            return True
        except Exception as e:
            session.rollback()
            print(f"Error deleting video task {task_id} from DB: {e}")
            return False
        finally:
            self.Session.remove()

    @retry_on_db_locked()
    def lock_image_fine_grained(self, image_id: int, annotation_type: str, username: str) -> bool:
        """
        [SOLID 细粒度并发锁] 
        对图片在指定的标注类别维度上进行并发协作锁定，解锁粗粒度整图死锁，使多标注员可并行标同图。
        """
        session = self.Session()
        try:
            from src.db.models import AnnotationLockModel
            import datetime
            db_type = self.config.get("database.db_type", "sqlite")
            
            # 1. 查找此图在此标注类型上是否已被他人锁定
            query = session.query(AnnotationLockModel).filter_by(image_id=image_id, annotation_type=annotation_type)
            if db_type in ("postgresql", "mysql"):
                lock_record = query.with_for_update().first()
            else:
                lock_record = query.first()
                
            now = datetime.datetime.utcnow()
            lock_timeout = float(self.config.get("database.lock_timeout_seconds", 900.0))
            
            if lock_record:
                if lock_record.locked_by != username:
                    # 检查是否过期，若没过期则锁定失败，防被覆盖
                    elapsed = (now - lock_record.locked_at).total_seconds() if lock_record.locked_at else lock_timeout
                    if elapsed < lock_timeout:
                        return False
                # 同一个人再次锁，或者锁已过期，则进行更新（自愈覆盖）
                lock_record.locked_by = username
                lock_record.locked_at = now
            else:
                # 写入新锁
                new_lock = AnnotationLockModel(
                    image_id=image_id,
                    annotation_type=annotation_type,
                    locked_by=username,
                    locked_at=now
                )
                session.add(new_lock)
            session.commit()
            return True
        except Exception as e:
            session.rollback()
            print(f"Error locking image fine grained {image_id} ({annotation_type}): {e}")
            return False
        finally:
            self.Session.remove()

    @retry_on_db_locked()
    def unlock_image_fine_grained(self, image_id: int, annotation_type: str, username: str) -> bool:
        """[SOLID 细粒度并发锁] 解除指定类别维度的标注锁定"""
        session = self.Session()
        try:
            from src.db.models import AnnotationLockModel
            import datetime
            query = session.query(AnnotationLockModel).filter_by(image_id=image_id, annotation_type=annotation_type)
            lock_record = query.first()
            if not lock_record:
                return True
                
            now = datetime.datetime.utcnow()
            lock_timeout = float(self.config.get("database.lock_timeout_seconds", 900.0))
            
            # 只有自己能解锁，或者是管理员，或者锁已经超时
            if lock_record.locked_by == username:
                session.delete(lock_record)
                session.commit()
                return True
            else:
                elapsed = (now - lock_record.locked_at).total_seconds() if lock_record.locked_at else lock_timeout
                if elapsed >= lock_timeout:
                    session.delete(lock_record)
                    session.commit()
                    return True
            return False
        except Exception as e:
            session.rollback()
            print(f"Error unlocking image fine grained {image_id}: {e}")
            return False
        finally:
            self.Session.remove()

    def check_image_lock_fine_grained(self, image_id: int, annotation_type: str) -> dict:
        """[SOLID 细粒度并发锁] 检测特定标注类别是否被锁定"""
        session = self.Session()
        try:
            from src.db.models import AnnotationLockModel
            import datetime
            lock_record = session.query(AnnotationLockModel).filter_by(image_id=image_id, annotation_type=annotation_type).first()
            if not lock_record:
                return {"is_locked": False, "locked_by": None, "remaining_seconds": 0.0}
                
            now = datetime.datetime.utcnow()
            lock_timeout = float(self.config.get("database.lock_timeout_seconds", 900.0))
            elapsed = (now - lock_record.locked_at).total_seconds() if lock_record.locked_at else lock_timeout
            
            if elapsed >= lock_timeout:
                return {"is_locked": False, "locked_by": None, "remaining_seconds": 0.0}
            return {
                "is_locked": True,
                "locked_by": lock_record.locked_by,
                "remaining_seconds": round(lock_timeout - elapsed, 1)
            }
        finally:
            self.Session.remove()

    @retry_on_db_locked()
    def lock_image(self, image_id: int, username: str) -> bool:
        """尝试对单张图片进行标注占用加锁"""
        session = self.Session()
        try:
            from src.db.models import ImageModel
            import datetime
            db_type = self.config.get("database.db_type", "sqlite")
            query = session.query(ImageModel).filter(ImageModel.id == image_id)
            if db_type in ("postgresql", "mysql"):
                img = query.with_for_update().first()
            else:
                img = query.first()
            if not img:
                return False
            # 引入锁定超时，假设最长锁定 15 分钟 (900秒)
            now = datetime.datetime.utcnow()
            lock_timeout = float(self.config.get("database.lock_timeout_seconds", 900.0))
            if img.locked_by and img.locked_by != username:
                if img.locked_at and (now - img.locked_at).total_seconds() < lock_timeout:
                    # 锁未超时且不是自己锁定的，加锁失败
                    return False
            img.locked_by = username
            img.locked_at = now
            session.commit()
            return True
        except Exception as e:
            session.rollback()
            print(f"Error locking image {image_id} in DB: {e}")
            return False
        finally:
            self.Session.remove()

    @retry_on_db_locked()
    def unlock_image(self, image_id: int, username: str) -> bool:
        """解锁单张图片的标注占用"""
        session = self.Session()
        try:
            from src.db.models import ImageModel
            db_type = self.config.get("database.db_type", "sqlite")
            query = session.query(ImageModel).filter(ImageModel.id == image_id)
            if db_type in ("postgresql", "mysql"):
                img = query.with_for_update().first()
            else:
                img = query.first()
            if not img:
                return False
            # 只有自己才能解锁自己加的锁（或者是超时锁）
            if img.locked_by == username or not img.locked_by:
                img.locked_by = None
                img.locked_at = None
                session.commit()
                return True
            else:
                # 判断锁是否已经超时，超时的锁任何人都能释放
                import datetime
                now = datetime.datetime.utcnow()
                lock_timeout = float(self.config.get("database.lock_timeout_seconds", 900.0))
                if img.locked_at and (now - img.locked_at).total_seconds() >= lock_timeout:
                    img.locked_by = None
                    img.locked_at = None
                    session.commit()
                    return True
            return False
        except Exception as e:
            session.rollback()
            print(f"Error unlocking image {image_id} in DB: {e}")
            return False
        finally:
            self.Session.remove()

    def check_image_lock(self, image_id: int) -> dict:
        """校验图片被谁加锁，是否超时"""
        session = self.Session()
        try:
            from src.db.models import ImageModel
            import datetime
            img = session.get(ImageModel, image_id)
            if not img or not img.locked_by:
                return {"is_locked": False, "locked_by": None, "remaining_seconds": 0.0}
            
            now = datetime.datetime.utcnow()
            lock_timeout = float(self.config.get("database.lock_timeout_seconds", 900.0))
            elapsed = (now - img.locked_at).total_seconds() if img.locked_at else lock_timeout
            if elapsed >= lock_timeout:
                # 已经超时，视为空闲
                return {"is_locked": False, "locked_by": None, "remaining_seconds": 0.0}
            return {
                "is_locked": True,
                "locked_by": img.locked_by,
                "remaining_seconds": round(lock_timeout - elapsed, 1)
            }
        finally:
            self.Session.remove()

    @retry_on_db_locked()
    def update_image_uncertainty(self, image_id: int, score: float) -> None:
        """更新图片的主动学习不确定度评分"""
        with self.session_scope() as session:
            from src.db.models import ImageModel
            db_type = self.config.get("database.db_type", "sqlite")
            query = session.query(ImageModel).filter(ImageModel.id == image_id)
            if db_type in ("postgresql", "mysql"):
                img = query.with_for_update().first()
            else:
                img = query.first()
            if img:
                img.uncertainty_score = score

    def get_active_recommend_images(self, limit: int = 10) -> List[Dict[str, Any]]:
        """
        主动学习样本智能推荐：
        引入“代表性与不确定性双重混合度量”算法，过滤冗余的高噪点相似图，
        确保推荐集既具有高不确定度，又维持良好的空间多样性。
        在推荐列表时，通过局部 BK-Tree 汉明距离去重强制滤除相似度在 90% 以上的重复样本，保证高信息量与多样性。
        """
        session = self.Session()
        try:
            from src.db.models import ImageModel
            # 1. 拉取更大规模的候选集（从配置读取最大候选集，严禁硬编码），以供去重和多样性过滤
            max_candidates = int(self.config.get("active_learning.max_candidates", 100))
            rows = session.query(ImageModel).filter_by(status='unlabeled').order_by(
                ImageModel.uncertainty_score.desc(), ImageModel.id.asc()
            ).limit(max_candidates).all()
            
            # 汉明距离计算逻辑
            def get_hamming_dist(h1: str, h2: str) -> int:
                if not h1 or not h2:
                    return 999
                bin1 = bin(int(h1, 16))[2:].zfill(64)
                bin2 = bin(int(h2, 16))[2:].zfill(64)
                return sum(c1 != c2 for c1, c2 in zip(bin1, bin2))
            
            # 尝试导入 BKTree 加速检索
            try:
                from src.processor.data_cleaner import BKTree
            except ImportError:
                BKTree = None
            
            # 从全局配置中读取多样性门限与相似度去重门限参数，严禁硬编码
            diversity_threshold = int(self.config.get("active_learning.diversity_threshold", 8))
            similarity_threshold = float(self.config.get("active_learning.similarity_filter_threshold", 0.90))
            # 对于 64 位特征指纹，相似度在 90% 以上意味着汉明距离 <= 64 * (1 - 0.90) = 6.4
            max_redundant_dist = 64 * (1.0 - similarity_threshold)
            
            # 使用 BK-Tree 进行去重检索
            local_tree = BKTree(get_hamming_dist) if BKTree else None
            
            # 判定阈值：只要汉明距离小于多样性门限，或者小于等于去重门限，都属于冗余
            search_dist = int(max(diversity_threshold - 1, max_redundant_dist))
            
            selected = []
            for r in rows:
                if len(selected) >= limit:
                    break
                    
                # 如果该样本没有哈希值，则直接推荐（以防未抽样去重的文件被漏掉）
                if not r.image_hash:
                    selected.append(r)
                    continue
                    
                # 校验与已入选集合的多样性距离与去重过滤
                is_redundant = False
                if local_tree:
                    # 使用 BK-Tree 的 log(N) 邻域搜索
                    matches = local_tree.search(r.image_hash, search_dist)
                    if matches:
                        is_redundant = True
                else:
                    # 降级：如果 BKTree 导入失败，回退到 Pairwise 循环比对
                    for sel in selected:
                        if sel.image_hash:
                            dist = get_hamming_dist(r.image_hash, sel.image_hash)
                            if dist < diversity_threshold or dist <= max_redundant_dist:
                                is_redundant = True
                                break
                                
                if not is_redundant:
                    selected.append(r)
                    if local_tree:
                        local_tree.insert(r.image_hash, r.id)
                    
            # 如果过滤后数量不足 limit，为了不留空，可以把过滤掉的样本按顺序补齐
            if len(selected) < limit and len(rows) > len(selected):
                for r in rows:
                    if len(selected) >= limit:
                        break
                    if r not in selected:
                        selected.append(r)
                        
            return [{
                "id": r.id,
                "filename": r.filename,
                "local_path": r.local_path,
                "status": r.status,
                "image_hash": r.image_hash,
                "uncertainty_score": r.uncertainty_score or 0.0,
                "created_at": r.created_at.strftime('%Y-%m-%d %H:%M:%S') if r.created_at else ""
            } for r in selected]
        finally:
            self.Session.remove()

    def get_images_page(self, last_id: int, limit: int) -> List[Dict[str, Any]]:
        """
        基于游标（Cursor Pagination）分页查询图片列表，用于流式数据集导出。
        """
        session = self.Session()
        try:
            from src.db.models import ImageModel
            rows = session.query(ImageModel).filter(ImageModel.id > last_id).order_by(ImageModel.id.asc()).limit(limit).all()
            return [{
                "id": r.id,
                "filename": r.filename,
                "local_path": r.local_path,
                "status": r.status,
                "image_hash": r.image_hash
            } for r in rows]
        finally:
            self.Session.remove()

    @retry_on_db_locked()
    def save_lidar_annotations(
        self,
        image_id: int,
        label: str,
        box_pos: Dict[str, float],
        box_size: Dict[str, float],
        box_yaw: float,
        version: int = 1
    ) -> bool:
        """
        保存 3D 激光雷达立体边界框标注。
        如果该 image_id 已存在标注则更新，否则插入新纪录。
        """
        with self.session_scope() as session:
            from src.db.models import LidarAnnotationModel
            existing = session.query(LidarAnnotationModel).filter_by(image_id=image_id).first()
            
            # 转为 JSON 字符串持久化
            pos_str = json.dumps(box_pos)
            size_str = json.dumps(box_size)
            
            if existing:
                existing.label = label
                existing.box_pos = pos_str
                existing.box_size = size_str
                existing.box_yaw = box_yaw
                existing.version = version
            else:
                new_ann = LidarAnnotationModel(
                    image_id=image_id,
                    label=label,
                    box_pos=pos_str,
                    box_size=size_str,
                    box_yaw=box_yaw,
                    version=version
                )
                session.add(new_ann)
            
            # 将对应图片状态设为已标注 labeled
            from src.db.models import ImageModel
            img = session.query(ImageModel).filter_by(id=image_id).first()
            if img:
                img.status = 'labeled'
                
        return True

    def get_lidar_annotations(self, image_id: int) -> List[Dict[str, Any]]:
        """
        获取指定图像的 3D 激光雷达立体连线标注。
        """
        session = self.Session()
        try:
            from src.db.models import LidarAnnotationModel
            rows = session.query(LidarAnnotationModel).filter_by(image_id=image_id).all()
            results = []
            for r in rows:
                try:
                    pos = json.loads(r.box_pos)
                except Exception:
                    pos = {"x": 0.0, "y": 0.0, "z": 0.0}
                    
                try:
                    size = json.loads(r.box_size)
                except Exception:
                    size = {"w": 1.0, "h": 1.0, "d": 1.0}
                    
                results.append({
                    "id": r.id,
                    "image_id": r.image_id,
                    "label": r.label,
                    "box_pos": pos,
                    "box_size": size,
                    "box_yaw": r.box_yaw,
                    "version": r.version,
                    "updated_at": r.updated_at.strftime('%Y-%m-%d %H:%M:%S') if r.updated_at else ""
                })
            return results
        finally:
            self.Session.remove()


