import os
import json
from typing import List, Dict, Any
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker, scoped_session
from src.config.config_manager import ConfigManager
import time
import random
from sqlalchemy.exc import OperationalError

def retry_on_db_locked(max_retries=5, initial_delay=0.1, backoff_factor=2.0):
    """
    SQLite 写锁自适应指数退避重试装饰器。
    用于防御高并发下多进程写入数据库被锁定的问题。
    """
    def decorator(func):
        def wrapper(*args, **kwargs):
            delay = initial_delay
            last_err = None
            for attempt in range(max_retries):
                try:
                    return func(*args, **kwargs)
                except OperationalError as e:
                    if "database is locked" in str(e).lower():
                        last_err = e
                        # 添加随机扰动 (Jitter) 防并发冲突共振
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
        
        # 1. 实例化 SQLAlchemy 引擎
        db_type = self.config.get("database.db_type", "sqlite")
        
        if db_type == "postgresql":
            # PostgreSQL 配置，从配置中读取连接池控制参数以防御高并发连接风暴
            pool_size = int(self.config.get("database.pool_size", 10))
            max_overflow = int(self.config.get("database.max_overflow", 20))
            pool_recycle = int(self.config.get("database.pool_recycle", 1800))
            db_url = self.config.get("database.pg_url", "postgresql://postgres:postgres@localhost:5432/shujucaiji")
            self.engine = create_engine(
                db_url,
                pool_size=pool_size,
                max_overflow=max_overflow,
                pool_recycle=pool_recycle,
                echo=False
            )
        else:
            # 默认 SQLite 引擎配置（timeout 从全局配置动态读取，以防高并发写锁超时）
            db_url = f"sqlite:///{os.path.abspath(self.db_path)}"
            sqlite_timeout = float(self.config.get("database.sqlite_timeout", 30.0))
            self.engine = create_engine(
                db_url, 
                connect_args={"timeout": sqlite_timeout},
                echo=False
            )
        
        # 2. 注册 SQLite WAL 模式设置事件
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
        
        # 4. 创建线程安全的 Session 代理
        self.session_factory = sessionmaker(bind=self.engine)
        self.Session = scoped_session(self.session_factory)
        
        # 全局缓存共享的 BK-Tree 实例，规避高频扫表重建的性能瓶颈
        self.bk_tree = None
        self._init_bk_tree()
        self._start_redis_listener()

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
        从数据库中初始化存活指纹并预构建全局 BK-Tree 缓存。
        """
        try:
            from src.processor.data_cleaner import BKTree
        except ImportError:
            print("Warning: BKTree class not found, skipping global BK-Tree initialization.")
            return

        def hamming_distance(hash1: str, hash2: str) -> int:
            if not hash1 or not hash2:
                return 999
            bin1 = bin(int(hash1, 16))[2:].zfill(64)
            bin2 = bin(int(hash2, 16))[2:].zfill(64)
            return sum(c1 != c2 for c1, c2 in zip(bin1, bin2))

        self.bk_tree = BKTree(hamming_distance)
        try:
            active_hashes = self.get_all_active_hashes()
            for record in active_hashes:
                h_val = record.get("image_hash")
                if h_val:
                    self.bk_tree.insert(h_val, record.get("id"))
            print(f"BK-Tree initialized globally with {len(active_hashes)} active hashes.")
        except Exception as e:
            print(f"Warning: Failed to load global hashes for BK-Tree: {e}")

    @retry_on_db_locked()
    def add_image(self, filename: str, local_path: str) -> int:
        """添加图片记录，如已存在则忽略"""
        session = self.Session()
        try:
            from src.db.models import ImageModel
            abs_path = os.path.abspath(local_path)
            # 通过本地绝对路径查找是否已存在
            img = session.query(ImageModel).filter_by(local_path=abs_path).first()
            if img:
                return img.id
                
            new_img = ImageModel(filename=filename, local_path=abs_path)
            session.add(new_img)
            session.commit()
            return new_img.id
        except Exception as e:
            session.rollback()
            print(f"Error adding image to database: {e}")
            return -1
        finally:
            self.Session.remove()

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
                "created_at": r.created_at.strftime('%Y-%m-%d %H:%M:%S') if r.created_at else ""
            } for r in rows]
        finally:
            self.Session.remove()

    def get_image_by_id(self, image_id: int) -> Dict[str, Any]:
        """获取单张图片信息"""
        session = self.Session()
        try:
            from src.db.models import ImageModel
            r = session.query(ImageModel).get(image_id)
            if r:
                return {
                    "id": r.id,
                    "filename": r.filename,
                    "local_path": r.local_path,
                    "status": r.status,
                    "image_hash": r.image_hash,
                    "created_at": r.created_at.strftime('%Y-%m-%d %H:%M:%S') if r.created_at else ""
                }
            return {}
        finally:
            self.Session.remove()

    def get_annotations_for_image(self, image_id: int) -> List[Dict[str, Any]]:
        """获取某张图片的所有标注记录"""
        session = self.Session()
        try:
            from src.db.models import AnnotationModel
            rows = session.query(AnnotationModel).filter_by(image_id=image_id).all()
            results = []
            for r in rows:
                item = {
                    "id": r.id,
                    "image_id": r.image_id,
                    "annotation_type": r.annotation_type,
                    "label": r.label,
                    "box": None,
                    "polygon": None,
                    "is_ai_prelabeled": r.is_ai_prelabeled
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
        保存某张图片的全部标注，这会覆盖该图片之前的标注，并更新图片状态。
        """
        session = self.Session()
        try:
            from src.db.models import AnnotationModel, ImageModel
            
            # 1. 删除旧标注
            session.query(AnnotationModel).filter_by(image_id=image_id, annotation_type=annotation_type).delete()
            
            # 2. 写入新标注
            for ann in ann_list:
                box_str = json.dumps(ann.get("box")) if ann.get("box") else None
                polygon_str = json.dumps(ann.get("polygon")) if ann.get("polygon") else None
                is_ai = 1 if ann.get("is_ai") else 0
                
                new_ann = AnnotationModel(
                    image_id=image_id,
                    annotation_type=annotation_type,
                    label=ann["label"],
                    box=box_str,
                    polygon=polygon_str,
                    is_ai_prelabeled=is_ai
                )
                session.add(new_ann)
                
            session.commit()
            
            # 3. 更新图片状态为已标注
            cnt = session.query(AnnotationModel).filter_by(image_id=image_id).count()
            status = "labeled" if cnt > 0 else "unlabeled"
            img = session.query(ImageModel).get(image_id)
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
            img = session.query(ImageModel).get(image_id)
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
            img = session.query(ImageModel).get(image_id)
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
            img = session.query(ImageModel).get(image_id)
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

    @retry_on_db_locked()
    def save_annotations_batch(self, batch_data: List[Dict[str, Any]]) -> None:
        """
        批量保存多个图片的标注，所有操作聚合在单次 ORM 事务中执行。
        """
        if not batch_data:
            return
            
        session = self.Session()
        try:
            from src.db.models import AnnotationModel, ImageModel
            for item in batch_data:
                image_id = item["image_id"]
                ann_type = item["annotation_type"]
                ann_list = item["annotations"]
                
                # 1. 删除旧标注
                session.query(AnnotationModel).filter_by(image_id=image_id, annotation_type=ann_type).delete()
                
                # 2. 写入新标注
                for ann in ann_list:
                    box_str = json.dumps(ann.get("box")) if ann.get("box") else None
                    polygon_str = json.dumps(ann.get("polygon")) if ann.get("polygon") else None
                    is_ai = 1 if ann.get("is_ai") else 0
                    
                    new_ann = AnnotationModel(
                        image_id=image_id,
                        annotation_type=ann_type,
                        label=ann["label"],
                        box=box_str,
                        polygon=polygon_str,
                        is_ai_prelabeled=is_ai
                    )
                    session.add(new_ann)
                    
                # 3. 动态更新对应图片状态
                session.flush()  # 刷入内存以统计 count
                cnt = session.query(AnnotationModel).filter_by(image_id=image_id).count()
                status = "labeled" if cnt > 0 else "unlabeled"
                img = session.query(ImageModel).get(image_id)
                if img:
                    img.status = status
                    
            session.commit()
        except Exception as e:
            session.rollback()
            print(f"Error saving batch annotations to DB: {e}")
        finally:
            self.Session.remove()

    def sync_bk_tree(self) -> None:
        """
        增量同步数据库中的新指纹到全局 BK-Tree 内存缓存，
        解决 Uvicorn 多 Worker 进程内存指纹缓存不一致性的问题。
        """
        if self.bk_tree is None:
            self._init_bk_tree()
            return
            
        try:
            active_hashes = self.get_all_active_hashes()
            for record in active_hashes:
                h_val = record.get("image_hash")
                image_id = record.get("id")
                if h_val:
                    self.bk_tree.insert(h_val, image_id)
        except Exception as e:
            print(f"Warning: Failed to sync BK-Tree: {e}")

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
