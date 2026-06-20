import json
import datetime
from typing import List, Dict, Any

class AnnotationRepository:
    def __init__(self, db):
        self.db = db

    def get_annotations_for_image(self, image_id: int) -> List[Dict[str, Any]]:
        """获取某张图片的所有标注记录"""
        session = self.db.Session()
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
                    "text_payload": r.text_payload,
                    "is_ai_prelabeled": r.is_ai_prelabeled,
                    "confidence": r.confidence,
                    "version": r.version
                }
                if r.box:
                    item["box"] = json.loads(r.box)
                if r.polygon:
                    item["polygon"] = json.loads(r.polygon)
                results.append(item)
            return results
        finally:
            self.db.Session.remove()

    def save_annotations(self, image_id: int, annotation_type: str, ann_list: List[Dict[str, Any]]) -> None:
        """保存单张图片的全部标注，版本控制增量保存"""
        session = self.db.Session()
        try:
            from src.db.models import AnnotationModel, ImageModel
            from sqlalchemy import func
            db_type = self.db.config.get("database.db_type", "sqlite")

            img_query = session.query(ImageModel).filter_by(id=image_id)
            if db_type in ("postgresql", "mysql"):
                img_query = img_query.with_for_update()
            img = img_query.first()

            max_v = session.query(func.max(AnnotationModel.version)).filter_by(
                image_id=image_id, annotation_type=annotation_type
            ).scalar()
            next_version = (max_v or 0) + 1

            for ann in ann_list:
                box_str = json.dumps(ann.get("box")) if ann.get("box") else None
                polygon_str = json.dumps(ann.get("polygon")) if ann.get("polygon") else None
                is_ai = 1 if ann.get("is_ai") else 0
                confidence = float(ann.get("confidence", 1.0))
                text_payload = ann.get("text_payload")
                if isinstance(text_payload, (dict, list)):
                    text_payload = json.dumps(text_payload, ensure_ascii=False)

                new_ann = AnnotationModel(
                    image_id=image_id,
                    annotation_type=annotation_type,
                    label=ann["label"],
                    box=box_str,
                    polygon=polygon_str,
                    is_ai_prelabeled=is_ai,
                    confidence=confidence,
                    text_payload=text_payload,
                    version=next_version
                )
                session.add(new_ann)

            session.flush()

            cnt = session.query(AnnotationModel).filter_by(image_id=image_id, version=next_version).count()
            status = "labeled" if cnt > 0 else "unlabeled"
            if img:
                img.status = status
            session.commit()
        except Exception as e:
            session.rollback()
            print(f"Error saving annotations to DB: {e}")
            raise
        finally:
            self.db.Session.remove()

    def save_annotations_batch(self, batch_data: List[Dict[str, Any]]) -> None:
        """批量保存多个图片的标注"""
        if not batch_data:
            return

        session = self.db.Session()
        try:
            from src.db.models import AnnotationModel, ImageModel
            from sqlalchemy import func
            db_type = self.db.config.get("database.db_type", "sqlite")

            image_ids = sorted(list(set(item["image_id"] for item in batch_data)))
            if db_type in ("postgresql", "mysql") and image_ids:
                session.query(ImageModel).filter(ImageModel.id.in_(image_ids)).with_for_update().all()

            for item in batch_data:
                image_id = item["image_id"]
                ann_type = item["annotation_type"]
                ann_list = item["annotations"]

                max_v = session.query(func.max(AnnotationModel.version)).filter_by(
                    image_id=image_id, annotation_type=ann_type
                ).scalar()
                next_version = (max_v or 0) + 1

                for ann in ann_list:
                    box_str = json.dumps(ann.get("box")) if ann.get("box") else None
                    polygon_str = json.dumps(ann.get("polygon")) if ann.get("polygon") else None
                    is_ai = 1 if ann.get("is_ai") else 0
                    confidence = float(ann.get("confidence", 1.0))
                    text_payload = ann.get("text_payload")
                    if isinstance(text_payload, (dict, list)):
                        text_payload = json.dumps(text_payload, ensure_ascii=False)

                    new_ann = AnnotationModel(
                        image_id=image_id,
                        annotation_type=ann_type,
                        label=ann["label"],
                        box=box_str,
                        polygon=polygon_str,
                        is_ai_prelabeled=is_ai,
                        confidence=confidence,
                        text_payload=text_payload,
                        version=next_version
                    )
                    session.add(new_ann)

                session.flush()
                cnt = session.query(AnnotationModel).filter_by(image_id=image_id, version=next_version).count()
                status = "labeled" if cnt > 0 else "unlabeled"
                img = session.get(ImageModel, image_id)
                if img:
                    img.status = status

            session.commit()
        except Exception as e:
            session.rollback()
            print(f"Error saving batch annotations to DB: {e}")
            raise
        finally:
            self.db.Session.remove()

    def get_annotation_history(self, image_id: int, annotation_type: str) -> List[Dict[str, Any]]:
        """获取某张图片某个标注类型的所有版本列表"""
        session = self.db.Session()
        try:
            from src.db.models import AnnotationModel
            rows = session.query(AnnotationModel).filter_by(
                image_id=image_id, annotation_type=annotation_type
            ).order_by(AnnotationModel.version.desc(), AnnotationModel.id.asc()).all()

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
                    "text_payload": r.text_payload,
                    "is_ai": bool(r.is_ai_prelabeled),
                    "confidence": r.confidence
                }
                version_map[v]["annotations"].append(item)
            return list(version_map.values())
        finally:
            self.db.Session.remove()

    def rollback_annotation_version(self, image_id: int, annotation_type: str, target_version: int) -> bool:
        """回滚标注版本"""
        session = self.db.Session()
        try:
            from src.db.models import AnnotationModel, ImageModel
            target_rows = session.query(AnnotationModel).filter_by(
                image_id=image_id, annotation_type=annotation_type, version=target_version
            ).all()
            if not target_rows:
                return False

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
                    text_payload=row.text_payload,
                    is_ai_prelabeled=row.is_ai_prelabeled,
                    confidence=row.confidence,
                    version=next_version
                )
                session.add(new_ann)
            session.commit()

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
            self.db.Session.remove()

    def get_all_labels(self, annotation_type: str) -> List[str]:
        """查询并获取所有已标注数据中该任务类型的非重复类别标签列表"""
        session = self.db.Session()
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
            self.db.Session.remove()

    def get_label_distribution(self, annotation_type: str) -> Dict[str, int]:
        """按标签聚合真实标注数量，供仪表盘展示类别频率。"""
        session = self.db.Session()
        try:
            from sqlalchemy import func
            from src.db.models import ImageModel, AnnotationModel

            rows = session.query(
                AnnotationModel.label,
                func.count(AnnotationModel.id)
            ).join(
                ImageModel, ImageModel.id == AnnotationModel.image_id
            ).filter(
                ImageModel.status == "labeled",
                AnnotationModel.annotation_type == annotation_type,
                AnnotationModel.label.isnot(None),
            ).group_by(
                AnnotationModel.label
            ).order_by(
                func.count(AnnotationModel.id).desc()
            ).all()

            return {label: int(count) for label, count in rows if label}
        finally:
            self.db.Session.remove()

    def get_labeled_dataset(self, annotation_type: str) -> List[Dict[str, Any]]:
        """获取用于训练数据包交付的已标注数据集。"""
        session = self.db.Session()
        try:
            from src.db.models import ImageModel, AnnotationModel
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
            self.db.Session.remove()

    def lock_image_fine_grained(self, image_id: int, annotation_type: str, username: str) -> bool:
        """细粒度并发标注锁定"""
        session = self.db.Session()
        try:
            from src.db.models import AnnotationLockModel
            db_type = self.db.config.get("database.db_type", "sqlite")

            query = session.query(AnnotationLockModel).filter_by(image_id=image_id, annotation_type=annotation_type)
            if db_type in ("postgresql", "mysql"):
                lock_record = query.with_for_update().first()
            else:
                lock_record = query.first()

            now = datetime.datetime.utcnow()
            lock_timeout = float(self.db.config.get("database.lock_timeout_seconds", 900.0))

            if lock_record:
                if lock_record.locked_by != username:
                    elapsed = (now - lock_record.locked_at).total_seconds() if lock_record.locked_at else lock_timeout
                    if elapsed < lock_timeout:
                        return False
                lock_record.locked_by = username
                lock_record.locked_at = now
            else:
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
            self.db.Session.remove()

    def unlock_image_fine_grained(self, image_id: int, annotation_type: str, username: str) -> bool:
        """细粒度并发标注解锁"""
        session = self.db.Session()
        try:
            from src.db.models import AnnotationLockModel
            query = session.query(AnnotationLockModel).filter_by(image_id=image_id, annotation_type=annotation_type)
            lock_record = query.first()
            if not lock_record:
                return True

            now = datetime.datetime.utcnow()
            lock_timeout = float(self.db.config.get("database.lock_timeout_seconds", 900.0))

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
            self.db.Session.remove()

    def check_image_lock_fine_grained(self, image_id: int, annotation_type: str) -> dict:
        """检测细粒度标注类别锁状态"""
        session = self.db.Session()
        try:
            from src.db.models import AnnotationLockModel
            lock_record = session.query(AnnotationLockModel).filter_by(image_id=image_id, annotation_type=annotation_type).first()
            if not lock_record:
                return {"is_locked": False, "locked_by": None, "remaining_seconds": 0.0}

            now = datetime.datetime.utcnow()
            lock_timeout = float(self.db.config.get("database.lock_timeout_seconds", 900.0))
            elapsed = (now - lock_record.locked_at).total_seconds() if lock_record.locked_at else lock_timeout

            if elapsed >= lock_timeout:
                return {"is_locked": False, "locked_by": None, "remaining_seconds": 0.0}
            return {
                "is_locked": True,
                "locked_by": lock_record.locked_by,
                "remaining_seconds": round(lock_timeout - elapsed, 1)
            }
        finally:
            self.db.Session.remove()

    def save_lidar_annotations(
        self,
        image_id: int,
        label: str,
        box_pos: Dict[str, float],
        box_size: Dict[str, float],
        box_yaw: float,
        version: int = 1
    ) -> bool:
        """保存 3D 激光雷达立体边界框标注"""
        with self.db.session_scope() as session:
            from src.db.models import LidarAnnotationModel
            existing = session.query(LidarAnnotationModel).filter_by(image_id=image_id).first()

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

            from src.db.models import ImageModel
            img = session.query(ImageModel).filter_by(id=image_id).first()
            if img:
                img.status = 'labeled'

        return True

    def get_lidar_annotations(self, image_id: int) -> List[Dict[str, Any]]:
        """获取指定图像的 3D 激光雷达立体连线标注"""
        session = self.db.Session()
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
            self.db.Session.remove()
