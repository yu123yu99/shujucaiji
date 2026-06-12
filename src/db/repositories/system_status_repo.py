import json
import datetime
import os
from typing import List, Dict, Any
from sqlalchemy import or_

class SystemStatusRepository:
    def __init__(self, db):
        self.db = db

    def set_system_status(self, key: str, value: str) -> None:
        """保存全局共享的系统配置或任务状态"""
        with self.db.session_scope() as session:
            from src.db.models import SystemStatusModel
            status = session.get(SystemStatusModel, key)
            if status:
                status.value = value
            else:
                new_status = SystemStatusModel(key=key, value=value)
                session.add(new_status)

    def get_system_status(self, key: str) -> Any:
        """获取全局共享的系统配置或任务状态"""
        session = self.db.Session()
        try:
            from src.db.models import SystemStatusModel
            status = session.get(SystemStatusModel, key)
            if status:
                return status.value
            return None
        finally:
            self.db.Session.remove()

    def get_all_celery_workers(self) -> List[Dict[str, Any]]:
        """获取所有已注册的 Celery Worker 状态记录"""
        session = self.db.Session()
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
            self.db.Session.remove()

    def delete_system_status(self, key: str) -> bool:
        """物理删除某个全局状态键值对"""
        session = self.db.Session()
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
            self.db.Session.remove()

    def delete_expired_statuses(
        self,
        prefixes: List[str],
        max_age_seconds: float,
        now: datetime.datetime = None,
    ) -> int:
        if not prefixes:
            return 0

        from src.db.models import SystemStatusModel

        cleanup_time = now or datetime.datetime.utcnow()
        cutoff = cleanup_time - datetime.timedelta(seconds=float(max_age_seconds))
        session = self.db.Session()
        try:
            rows = session.query(SystemStatusModel).filter(
                SystemStatusModel.updated_at < cutoff,
                or_(*(SystemStatusModel.key.like(f"{prefix}%") for prefix in prefixes)),
            ).all()
            for row in rows:
                session.delete(row)
            session.commit()
            return len(rows)
        except Exception:
            session.rollback()
            raise
        finally:
            self.db.Session.remove()

    def delete_missing_export_statuses(self, prefix: str) -> int:
        if not prefix:
            return 0

        from src.db.models import SystemStatusModel

        session = self.db.Session()
        try:
            rows = session.query(SystemStatusModel).filter(
                SystemStatusModel.key.like(f"{prefix}%")
            ).all()
            deleted = 0
            for row in rows:
                try:
                    payload = json.loads(row.value or "{}")
                except (TypeError, ValueError):
                    continue
                if payload.get("status") != "completed":
                    continue
                zip_path = payload.get("zip_path")
                if zip_path and os.path.isfile(os.path.abspath(zip_path)):
                    continue
                session.delete(row)
                deleted += 1
            session.commit()
            return deleted
        except Exception:
            session.rollback()
            raise
        finally:
            self.db.Session.remove()
