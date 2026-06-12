import datetime
from typing import List, Dict, Any

class TaskRepository:
    def __init__(self, db):
        self.db = db

    def add_video_task(self, task_id: str, video_path: str) -> None:
        """记录视频处理任务入库"""
        session = self.db.Session()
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
            self.db.Session.remove()

    def update_video_task(self, task_id: str, status: str, progress: float, message: str, processed_path: str = None) -> None:
        """更新视频处理任务状态"""
        session = self.db.Session()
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
            self.db.Session.remove()

    def get_video_task_by_id(self, task_id: str) -> Dict[str, Any]:
        """获取单个视频任务信息"""
        session = self.db.Session()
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
                    "created_at": r.created_at.strftime('%Y-%m-%d %H:%M:%S') if r.created_at else "",
                    "updated_at": r.updated_at.strftime('%Y-%m-%d %H:%M:%S') if r.updated_at else "",
                }
            return {}
        finally:
            self.db.Session.remove()

    def get_all_video_tasks(self) -> List[Dict[str, Any]]:
        """获取所有视频任务列表"""
        session = self.db.Session()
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
                "created_at": r.created_at.strftime('%Y-%m-%d %H:%M:%S') if r.created_at else "",
                "updated_at": r.updated_at.strftime('%Y-%m-%d %H:%M:%S') if r.updated_at else "",
            } for r in rows]
        finally:
            self.db.Session.remove()

    def recover_stale_processing_tasks(
        self,
        timeout_seconds: float,
        now: datetime.datetime = None,
    ) -> int:
        from src.db.models import VideoTaskModel

        recovery_time = now or datetime.datetime.utcnow()
        cutoff = recovery_time - datetime.timedelta(seconds=float(timeout_seconds))
        session = self.db.Session()
        try:
            stale_tasks = session.query(VideoTaskModel).filter(
                VideoTaskModel.status == "processing",
                VideoTaskModel.updated_at < cutoff,
            ).all()
            for task in stale_tasks:
                task.status = "failed"
                task.message = "Stale processing task recovered during startup."
                task.updated_at = recovery_time
            session.commit()
            return len(stale_tasks)
        except Exception:
            session.rollback()
            raise
        finally:
            self.db.Session.remove()

    def delete_video_task(self, task_id: str) -> bool:
        """物理删除视频任务记录"""
        session = self.db.Session()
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
            self.db.Session.remove()
