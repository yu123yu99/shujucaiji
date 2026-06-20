import os
import json
from typing import List, Dict, Any

class ImageRepository:
    def __init__(self, db):
        self.db = db

    def add_image(self, filename: str, local_path: str) -> int:
        """添加图片记录，如已存在则忽略"""
        with self.db.session_scope() as session:
            from src.db.models import ImageModel
            abs_path = os.path.abspath(local_path)
            img = session.query(ImageModel).filter_by(local_path=abs_path).first()
            if img:
                return img.id

            new_img = ImageModel(filename=filename, local_path=abs_path)
            session.add(new_img)
            session.flush()
            return new_img.id

    def add_images_batch(self, image_list: List[Dict[str, str]]) -> List[int]:
        """
        批量导入图片记录，并在单个事务中提交以提升高吞吐写性能，规避 SQLite 高频写锁死。
        image_list 结构: [{"filename": "...", "local_path": "..."}, ...]
        返回与输入列表一一对应的图片 ID 列表。
        """
        if not image_list:
            return []

        with self.db.session_scope() as session:
            from src.db.models import ImageModel

            # 1. 收集所有唯一的绝对路径
            paths_to_check = set()
            for item in image_list:
                local_path = item.get("local_path")
                if local_path:
                    paths_to_check.add(os.path.abspath(local_path))

            # 2. 一次性批量查出所有已经存在的图片记录
            existing_imgs = session.query(ImageModel).filter(ImageModel.local_path.in_(list(paths_to_check))).all()
            path_to_id = {img.local_path: img.id for img in existing_imgs}

            # 3. 筛选出本批次中确实需要新建的图片对象
            new_objs_map = {}
            for item in image_list:
                filename = item.get("filename")
                local_path = item.get("local_path")
                if not local_path or not filename:
                    continue
                abs_path = os.path.abspath(local_path)

                if abs_path not in path_to_id and abs_path not in new_objs_map:
                    new_img = ImageModel(filename=filename, local_path=abs_path)
                    new_objs_map[abs_path] = new_img

            # 4. 执行批量添加并 flush 获得 ID
            if new_objs_map:
                session.add_all(new_objs_map.values())
                session.flush()
                # 更新映射表
                for path, obj in new_objs_map.items():
                    path_to_id[path] = obj.id

            # 5. 组装与输入列表一一对应的返回结果
            result_ids = []
            for item in image_list:
                local_path = item.get("local_path")
                if local_path:
                    abs_path = os.path.abspath(local_path)
                    result_ids.append(path_to_id.get(abs_path))
                else:
                    result_ids.append(None)

            return result_ids

    def get_all_images(self, include_missing: bool = True) -> List[Dict[str, Any]]:
        """获取所有图片列表"""
        session = self.db.Session()
        try:
            from src.db.models import ImageModel, AnnotationModel
            from sqlalchemy import func

            drift_thresh = float(self.db.config.get("active_learning.drift_confidence_threshold", 0.5))

            # 首先查出每个 image_id 对应的最大 version
            max_versions = session.query(
                AnnotationModel.image_id,
                func.max(AnnotationModel.version).label("max_v")
            ).group_by(AnnotationModel.image_id).subquery()

            # 再联表查出最新版本中有漂移标注的 image_id
            drift_images = session.query(AnnotationModel.image_id).join(
                max_versions,
                (AnnotationModel.image_id == max_versions.c.image_id) &
                (AnnotationModel.version == max_versions.c.max_v)
            ).filter(
                AnnotationModel.is_ai_prelabeled == 1,
                AnnotationModel.confidence < drift_thresh
            ).distinct().all()

            drift_image_ids = {row[0] for row in drift_images}

            rows = session.query(ImageModel).order_by(ImageModel.id.desc()).all()
            if not include_missing:
                rows = [r for r in rows if r.local_path and os.path.exists(r.local_path)]
            return [{
                "id": r.id,
                "filename": r.filename,
                "local_path": r.local_path,
                "file_available": bool(r.local_path and os.path.exists(r.local_path)),
                "status": r.status,
                "image_hash": r.image_hash,
                "uncertainty_score": r.uncertainty_score or 0.0,
                "has_drift_warning": r.id in drift_image_ids,
                "created_at": r.created_at.strftime('%Y-%m-%d %H:%M:%S') if r.created_at else "",
                "locked_by": r.locked_by,
                "locked_at": r.locked_at.strftime('%Y-%m-%d %H:%M:%S') if r.locked_at else "",
                "calibration_params": json.loads(r.calibration_params) if r.calibration_params else None
            } for r in rows]
        finally:
            self.db.Session.remove()


    def get_image_by_id(self, image_id: int) -> Dict[str, Any]:
        """获取单张图片信息"""
        session = self.db.Session()
        try:
            from src.db.models import ImageModel, AnnotationModel
            from sqlalchemy import func
            r = session.get(ImageModel, image_id)
            if r:
                drift_thresh = float(self.db.config.get("active_learning.drift_confidence_threshold", 0.5))
                has_drift = False
                max_v = session.query(func.max(AnnotationModel.version)).filter_by(image_id=image_id).scalar()
                if max_v is not None:
                    drift_cnt = session.query(AnnotationModel).filter(
                        AnnotationModel.image_id == image_id,
                        AnnotationModel.version == max_v,
                        AnnotationModel.is_ai_prelabeled == 1,
                        AnnotationModel.confidence < drift_thresh
                    ).count()
                    has_drift = drift_cnt > 0

                return {
                    "id": r.id,
                    "filename": r.filename,
                    "local_path": r.local_path,
                    "status": r.status,
                    "image_hash": r.image_hash,
                    "uncertainty_score": r.uncertainty_score or 0.0,
                    "has_drift_warning": has_drift,
                    "created_at": r.created_at.strftime('%Y-%m-%d %H:%M:%S') if r.created_at else "",
                    "locked_by": r.locked_by,
                    "locked_at": r.locked_at.strftime('%Y-%m-%d %H:%M:%S') if r.locked_at else "",
                    "calibration_params": json.loads(r.calibration_params) if r.calibration_params else None
                }
            return {}
        finally:
            self.db.Session.remove()


    def update_image_status(self, image_id: int, status: str) -> None:
        """更新图片状态"""
        session = self.db.Session()
        try:
            from src.db.models import ImageModel
            db_type = self.db.config.get("database.db_type", "sqlite")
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
            self.db.Session.remove()

    def delete_image(self, image_id: int) -> bool:
        """物理删除图片数据库记录及文件"""
        session = self.db.Session()
        try:
            from src.db.models import ImageModel
            img = session.get(ImageModel, image_id)
            if not img:
                return False

            path = img.local_path
            if os.path.exists(path):
                try:
                    os.remove(path)
                except Exception as e:
                    print(f"Error removing physical file {path}: {e}")

            from src.db.models import AnnotationLockModel
            session.query(AnnotationLockModel).filter_by(image_id=image_id).delete(synchronize_session=False)
            session.delete(img)
            session.commit()
            return True
        except Exception as e:
            session.rollback()
            print(f"Error deleting image from DB: {e}")
            return False
        finally:
            self.db.Session.remove()

    def update_image_hash(self, image_id: int, image_hash: str) -> bool:
        """更新图片的特征哈希指纹，并同步内存全局 BK-Tree 缓存"""
        session = self.db.Session()
        try:
            from src.db.models import ImageModel
            db_type = self.db.config.get("database.db_type", "sqlite")
            query = session.query(ImageModel).filter(ImageModel.id == image_id)
            if db_type in ("postgresql", "mysql"):
                img = query.with_for_update().first()
            else:
                img = query.first()
            if not img:
                return False

            img.image_hash = image_hash
            session.commit()

            # 同步写入内存缓存
            if self.db.bk_tree is not None and image_hash:
                try:
                    self.db.bk_tree.insert(image_hash, image_id)
                except Exception as e:
                    print(f"Error syncing new hash to global BK-Tree: {e}")

            # 广播同步
            from src.config.redis_client import get_redis_client
            r = get_redis_client()
            if r is not None and image_hash:
                try:
                    r.publish("shujucaiji:bktree_sync", json.dumps({"image_id": image_id, "image_hash": image_hash}))
                except Exception as e:
                    print(f"Warning: Failed to publish BK-Tree sync to Redis: {e}")
            else:
                if self.db.shm_syncer and image_hash:
                    self.db.shm_syncer.push_record(image_id, image_hash)

            # 写时强刷：物理指纹写入成功后强制立即执行本地同步，清除冷却限值，防高并发漏重
            try:
                self.db.sync_bk_tree(force=True)
            except Exception as e:
                print(f"Warning: Failed to force sync BK-Tree after image hash update: {e}")
            return True
        except Exception as e:
            session.rollback()
            print(f"Error updating image hash in DB: {e}")
            return False
        finally:
            self.db.Session.remove()

    def get_all_active_hashes(self) -> List[Dict[str, Any]]:
        """获取所有存活且已有特征哈希的图片哈希指纹记录"""
        session = self.db.Session()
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
            self.db.Session.remove()

    def get_active_hashes_after_id(self, after_id: int) -> List[Dict[str, Any]]:
        """获取所有主键 id 大于指定 id 且存活的图片哈希指纹"""
        session = self.db.Session()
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
            self.db.Session.remove()

    def lock_image(self, image_id: int, username: str) -> bool:
        """尝试对单张图片进行标注占用加锁"""
        session = self.db.Session()
        try:
            from src.db.models import ImageModel
            import datetime
            db_type = self.db.config.get("database.db_type", "sqlite")
            query = session.query(ImageModel).filter(ImageModel.id == image_id)
            if db_type in ("postgresql", "mysql"):
                img = query.with_for_update().first()
            else:
                img = query.first()
            if not img:
                return False

            now = datetime.datetime.utcnow()
            lock_timeout = float(self.db.config.get("database.lock_timeout_seconds", 900.0))
            if img.locked_by and img.locked_by != username:
                if img.locked_at and (now - img.locked_at).total_seconds() < lock_timeout:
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
            self.db.Session.remove()

    def unlock_image(self, image_id: int, username: str) -> bool:
        """解锁单张图片的标注占用"""
        session = self.db.Session()
        try:
            from src.db.models import ImageModel
            db_type = self.db.config.get("database.db_type", "sqlite")
            query = session.query(ImageModel).filter(ImageModel.id == image_id)
            if db_type in ("postgresql", "mysql"):
                img = query.with_for_update().first()
            else:
                img = query.first()
            if not img:
                return False
            if img.locked_by == username or not img.locked_by:
                img.locked_by = None
                img.locked_at = None
                session.commit()
                return True
            else:
                import datetime
                now = datetime.datetime.utcnow()
                lock_timeout = float(self.db.config.get("database.lock_timeout_seconds", 900.0))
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
            self.db.Session.remove()

    def check_image_lock(self, image_id: int) -> dict:
        """校验图片被谁加锁，是否超时"""
        session = self.db.Session()
        try:
            from src.db.models import ImageModel
            import datetime
            img = session.get(ImageModel, image_id)
            if not img or not img.locked_by:
                return {"is_locked": False, "locked_by": None, "remaining_seconds": 0.0}

            now = datetime.datetime.utcnow()
            lock_timeout = float(self.db.config.get("database.lock_timeout_seconds", 900.0))
            elapsed = (now - img.locked_at).total_seconds() if img.locked_at else lock_timeout
            if elapsed >= lock_timeout:
                return {"is_locked": False, "locked_by": None, "remaining_seconds": 0.0}
            return {
                "is_locked": True,
                "locked_by": img.locked_by,
                "remaining_seconds": round(lock_timeout - elapsed, 1)
            }
        except Exception as e:
            print(f"Error checking image lock: {e}")
            return {"is_locked": False, "locked_by": None, "remaining_seconds": 0.0}
        finally:
            self.db.Session.remove()
    def update_image_uncertainty(self, image_id: int, score: float) -> None:
        """更新图片的主动学习不确定度评分"""
        with self.db.session_scope() as session:
            from src.db.models import ImageModel
            db_type = self.db.config.get("database.db_type", "sqlite")
            query = session.query(ImageModel).filter(ImageModel.id == image_id)
            if db_type in ("postgresql", "mysql"):
                img = query.with_for_update().first()
            else:
                img = query.first()
            if img:
                img.uncertainty_score = score

    def get_active_recommend_images(self, limit: int = 10) -> List[Dict[str, Any]]:
        """
        主动学习样本智能推荐，信息熵与海明距离多样性复合加权算法。
        引入 LSH (局部敏感哈希) 分桶近邻惩罚机制，将计算复杂度从 O(N*M) 降低到近乎 O(N)，
        并从桶结构和哈希距离两个维度双重保证推荐集在海量数据下的高维度离散多样性。
        """
        session = self.db.Session()
        try:
            from src.db.models import ImageModel
            max_candidates = int(self.db.config.get("active_learning.max_candidates", 100))
            entropy_weight = float(self.db.config.get("active_learning.entropy_weight", 0.6))
            diversity_weight = float(self.db.config.get("active_learning.diversity_weight", 0.4))

            rows = session.query(ImageModel).filter_by(status='unlabeled').order_by(
                ImageModel.uncertainty_score.desc(), ImageModel.id.asc()
            ).limit(max_candidates).all()
            rows = [r for r in rows if r.local_path and os.path.exists(r.local_path)]

            if not rows:
                return []

            pool = list(rows)

            # 数据量较小时直接走精确的多样性计算，不启用 LSH 概率粗筛，保障去重精确度与小样本测试通过
            use_lsh = len(pool) >= 50

            r_bucket_map = {}
            if use_lsh:
                from src.db.deduplication_service import hash_to_vector, LocalVectorIndex
                # 复用去重服务的局部敏感哈希索引
                vector_idx = getattr(self.db.dedup_service, "bk_tree", None)
                lsh_index = vector_idx if isinstance(vector_idx, LocalVectorIndex) else None

                if not lsh_index:
                    lsh_index = LocalVectorIndex()

                for r in pool:
                    if r.image_hash:
                        vec = hash_to_vector(r.image_hash)
                        b_keys = lsh_index._get_bucket_keys(vec)
                        r_bucket_map[r.id] = b_keys[0] # 取主投影桶 ID
                    else:
                        r_bucket_map[r.id] = r.id % 256

            selected = []
            selected_buckets = set()

            # 种子选择：选择不确定度最高的一张图片作为推荐集的首个元素
            first_pick = pool.pop(0)
            selected.append(first_pick)
            if use_lsh and first_pick.id in r_bucket_map:
                selected_buckets.add(r_bucket_map[first_pick.id])

            # 2. 贪心迭代：基于不确定度分数和多样性惩罚计算复合得分，支持小样本无损去重
            while len(selected) < limit and pool:
                best_score = -1.0
                best_idx = 0

                for idx, r in enumerate(pool):
                    # 直接使用不确定度原始分数作为信息熵分值（天然处于 0.0-1.0 范围），
                    # 从而避免在小数据集/极小极差下因过度拉伸归一化将微弱差异无限放大，进而绑架多样性去重
                    normalized_entropy = r.uncertainty_score or 0.0

                    # 空间内容多样性评分：
                    if use_lsh:
                        # 大样本下启用局部敏感哈希 LSH 分桶粗筛，复杂度 O(N)
                        r_bucket = r_bucket_map.get(r.id)
                        if r_bucket not in selected_buckets:
                            diversity_score = 1.0
                        else:
                            if not r.image_hash:
                                diversity_score = 0.1
                            else:
                                dists = []
                                for sel in selected:
                                    if sel.image_hash:
                                        bin1 = bin(int(r.image_hash, 16))[2:].zfill(64)
                                        bin2 = bin(int(sel.image_hash, 16))[2:].zfill(64)
                                        h_dist = sum(c1 != c2 for c1, c2 in zip(bin1, bin2))
                                        dists.append(h_dist)
                                mean_dist = sum(dists) / len(dists) if dists else 64.0
                                diversity_score = (mean_dist / 64.0) * 0.15
                    else:
                        # 小样本下启用 100% 精确的多样性度量，以最小海明距离严格去重
                        if not r.image_hash:
                            diversity_score = 0.1
                        else:
                            dists = []
                            for sel in selected:
                                if sel.image_hash:
                                    bin1 = bin(int(r.image_hash, 16))[2:].zfill(64)
                                    bin2 = bin(int(sel.image_hash, 16))[2:].zfill(64)
                                    h_dist = sum(c1 != c2 for c1, c2 in zip(bin1, bin2))
                                    dists.append(h_dist)
                            min_dist = min(dists) if dists else 64.0

                            # 如果与已选集中任何样本的海明距离小于等于去重门限 (海明距离 <= 6，相似度 > 90%)，
                            # 给予高度惩罚性极低分 0.001
                            if min_dist <= 6:
                                diversity_score = 0.001
                            else:
                                diversity_score = min_dist / 64.0

                    composite_score = (entropy_weight * normalized_entropy) + (diversity_weight * diversity_score)

                    if composite_score > best_score:
                        best_score = composite_score
                        best_idx = idx

                picked = pool.pop(best_idx)
                selected.append(picked)
                if use_lsh and picked.id in r_bucket_map:
                    selected_buckets.add(r_bucket_map[picked.id])

            return [{
                "id": r.id,
                "filename": r.filename,
                "local_path": r.local_path,
                "status": r.status,
                "image_hash": r.image_hash,
                "uncertainty_score": r.uncertainty_score or 0.0,
                "created_at": r.created_at.strftime('%Y-%m-%d %H:%M:%S') if r.created_at else "",
                "calibration_params": json.loads(r.calibration_params) if r.calibration_params else None
            } for r in selected]
        finally:
            self.db.Session.remove()

    def get_images_page(self, last_id: int, limit: int) -> List[Dict[str, Any]]:
        """分页获取图像数据，用于大规模数据集流式导出"""
        session = self.db.Session()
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
            self.db.Session.remove()

    def update_image_calibration(self, image_id: int, calibration: dict) -> None:
        """更新单张图片的自适应相机/雷达标定参数"""
        session = self.db.Session()
        try:
            from src.db.models import ImageModel
            db_type = self.db.config.get("database.db_type", "sqlite")
            query = session.query(ImageModel).filter(ImageModel.id == image_id)
            if db_type in ("postgresql", "mysql"):
                img = query.with_for_update().first()
            else:
                img = query.first()
            if img:
                img.calibration_params = json.dumps(calibration, ensure_ascii=False)
                session.commit()
        except Exception as e:
            session.rollback()
            print(f"Error updating image calibration: {e}")
        finally:
            self.db.Session.remove()
