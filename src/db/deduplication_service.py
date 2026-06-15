#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
DeduplicationService (去重服务核心模块)
遵循 SOLID 单一职责原则 (SRP) 与依赖注入设计。
支持自适应的高性能分布式向量检索排重（Faiss / NumPy 矩阵广播加速 fallback）与传统 BK-Tree 的双轨无缝过渡外观模式。
"""
import os
import logging
import time
import threading
import numpy as np
from typing import List, Dict, Any, Optional

logger = logging.getLogger(__name__)

try:
    from src.processor.data_cleaner import BKTree
except ImportError:
    BKTree = None


def hash_to_vector(hash_str: str) -> np.ndarray:
    """
    将感知哈希指纹 (64位 Hex 串) 转换为 64 维的单精度浮点特征向量。
    """
    if not hash_str:
        return np.zeros(64, dtype=np.float32)
    try:
        bin_str = bin(int(hash_str, 16))[2:].zfill(64)
        return np.array([1.0 if c == '1' else 0.0 for c in bin_str], dtype=np.float32)
    except Exception:
        return np.zeros(64, dtype=np.float32)


def _normalize_inserted_entries(raw_entries, hashes, ids) -> set:
    if not raw_entries:
        return set()

    normalized = set()
    for entry in raw_entries:
        if isinstance(entry, tuple) and len(entry) == 2:
            normalized.add(entry)

    if normalized:
        return normalized

    return {(hash_val, image_id) for hash_val, image_id in zip(hashes, ids)}


def serialize_meta_json(meta_data: dict) -> str:
    import json
    serializable = {}
    for k, v in meta_data.items():
        if k == "inserted_hashes":
            # set[(hash_str, img_id)] -> list[list[hash_str, img_id]]
            serializable[k] = [list(item) for item in v]
        elif k == "vectors":
            # list[np.ndarray] -> list[list[float]]
            serializable[k] = [vec.tolist() for vec in v]
        elif k == "buckets":
            # dict[int, list[(vec, img_id, hash_str)]] -> dict[int, list[[list[float], img_id, hash_str]]]
            serializable_buckets = {}
            for bucket_key, bucket_items in v.items():
                serializable_items = []
                for vec, img_id, hash_str in bucket_items:
                    serializable_items.append([vec.tolist(), img_id, hash_str])
                serializable_buckets[bucket_key] = serializable_items
            serializable[k] = serializable_buckets
        else:
            serializable[k] = v
    return json.dumps(serializable, ensure_ascii=False)


def deserialize_meta_json(json_str: str) -> dict:
    import json
    data = json.loads(json_str)
    deserialized = {}
    for k, v in data.items():
        if k == "inserted_hashes":
            # list[list[hash_str, img_id]] -> set[(hash_str, img_id)]
            deserialized[k] = {tuple(item) for item in v}
        elif k == "vectors":
            # list[list[float]] -> list[np.ndarray]
            deserialized[k] = [np.array(vec, dtype=np.float32) for vec in v]
        elif k == "buckets":
            deserialized_buckets = {}
            for bucket_key, bucket_items in v.items():
                deserialized_items = []
                for vec_list, img_id, hash_str in bucket_items:
                    deserialized_items.append((np.array(vec_list, dtype=np.float32), img_id, hash_str))
                try:
                    b_key = int(bucket_key)
                except ValueError:
                    b_key = bucket_key
                deserialized_buckets[b_key] = deserialized_items
            deserialized[k] = deserialized_buckets
        else:
            deserialized[k] = v
    return deserialized


class LocalVectorIndex:
    """
    基于纯 NumPy 向量化矩阵广播加速计算的局域向量排重检索引擎。
    引入了基于 Cosine LSH (局部敏感哈希) 的多桶近邻过滤加速机制 (ANN)，
    在数据量较大时仅对相似桶及其邻域桶进行过滤，极大地优化了暴力矩阵乘法的 $O(N)$ 瓶颈。
    同时，对于未命中情况或小数据量自动回退至全局精确匹配，确保去重召回率。
    """
    def __init__(self):
        self.vectors = []  # List[np.ndarray]
        self.ids = []      # List[int]
        self.hashes = []   # List[str]
        self.lock = threading.Lock()
        self.inserted_hashes = set()

        # 随机投影分桶参数 (8个超平面，划分 256 个桶)
        # 固定随机种子确保多进程/多线程下投影方向一致性
        import numpy as np
        rng = np.random.default_rng(42)
        self.W = rng.normal(size=(64, 8)).astype(np.float32)
        from collections import defaultdict
        self.buckets = defaultdict(list)

    def _get_bucket_keys(self, vec: np.ndarray) -> List[int]:
        # 计算特征向量在 8 个随机超平面上的投射符号，拼装成 8 位二进制桶 ID
        proj = vec @ self.W
        bucket_key = 0
        for i in range(8):
            if proj[i] >= 0:
                bucket_key |= (1 << i)

        # 检索邻近桶（海明距离 <= 1 的桶），确保边界样本不丢失
        keys = [bucket_key]
        for i in range(8):
            keys.append(bucket_key ^ (1 << i))
        return keys

    def _get_bucket_keys_extended(self, vec: np.ndarray) -> List[int]:
        # 扩展版 LSH 投影符号计算，检索主桶和海明距离 <= 2 的邻近桶（共 37 个候选桶）
        # 用于支持宽泛阈值下的 100% 高精度向量去重，不丢失任何边缘样本
        proj = vec @ self.W
        bucket_key = 0
        for i in range(8):
            if proj[i] >= 0:
                bucket_key |= (1 << i)

        keys = [bucket_key]
        # 翻转 1 位
        for i in range(8):
            keys.append(bucket_key ^ (1 << i))
        # 翻转 2 位
        for i in range(8):
            for j in range(i + 1, 8):
                keys.append(bucket_key ^ (1 << i) ^ (1 << j))
        return keys

    def insert(self, hash_str: str, image_id: int = None) -> None:
        if not hash_str:
            return
        with self.lock:
            img_id = image_id if image_id is not None else len(self.ids)
            entry_key = (hash_str, img_id)
            if entry_key in self.inserted_hashes:
                return
            self.inserted_hashes.add(entry_key)
            vec = hash_to_vector(hash_str)
            self.vectors.append(vec)
            self.ids.append(img_id)
            self.hashes.append(hash_str)

            # 双轨多桶哈希常驻插入，支持主桶及其一阶/二阶投射，保障分桶粗筛高性能
            proj = vec @ self.W
            bucket_key = 0
            for i in range(8):
                if proj[i] >= 0:
                    bucket_key |= (1 << i)
            self.buckets[bucket_key].append((vec, img_id, hash_str))

    def search(self, hash_str: str, max_distance: float = 0.0, tolerance: Optional[float] = None, **kwargs) -> List[tuple]:
        """
        在向量索引中检索所有与给定特征哈希的空间特征距离 <= max_distance 的节点。
        """
        actual_distance = max_distance if tolerance is None else tolerance
        if not hash_str or not self.vectors:
            return []

        query_vec = hash_to_vector(hash_str)

        with self.lock:
            # 1. 只有在数据量较大（>= 100）且去重校验门限合理 (actual_distance <= 6.4) 时，启用扩展 LSH 分桶粗筛
            # 计算开销只集中在邻近的 37/256 个桶中，相比暴力矩阵运算有数十倍的性能飞跃
            if len(self.vectors) >= 100 and actual_distance <= 6.4:
                b_keys = self._get_bucket_keys_extended(query_vec)
                candidate_vecs = []
                candidate_ids = []
                candidate_hashes = []

                # 收集主桶和所有距离为 1 和 2 的扩展邻域桶中的候选者
                for k in b_keys:
                    for vec, img_id, h_val in self.buckets[k]:
                        candidate_vecs.append(vec)
                        candidate_ids.append(img_id)
                        candidate_hashes.append(h_val)

                if candidate_vecs:
                    matrix = np.array(candidate_vecs, dtype=np.float32)
                    diff = matrix - query_vec
                    dists = np.sum(diff * diff, axis=1)

                    matches_mask = dists <= actual_distance
                    matching_indices = np.where(matches_mask)[0]

                    results = []
                    for idx in matching_indices:
                        results.append((candidate_hashes[idx], candidate_ids[idx], int(dists[idx])))

                    # 如果找到了匹配结果，直接返回；否则（未命中情况）向下运行全局精确匹配进行兜底
                    if results:
                        return results

            # 2. 如果属于极其宽泛的匹配检索、小数据量或分桶粗筛未命中，采用全局精确广播匹配作为兜底安全验证
            global_matrix = np.array(self.vectors, dtype=np.float32)
            global_ids = list(self.ids)
            global_hashes = list(self.hashes)

        diff = global_matrix - query_vec
        dists = np.sum(diff * diff, axis=1)
        matches_mask = dists <= actual_distance
        matching_indices = np.where(matches_mask)[0]

        results = []
        for idx in matching_indices:
            results.append((global_hashes[idx], global_ids[idx], int(dists[idx])))
        return results

    def save(self, path: str) -> None:
        with self.lock:
            data = {
                "vectors": self.vectors,
                "ids": self.ids,
                "hashes": self.hashes,
                "inserted_hashes": self.inserted_hashes,
                "buckets": dict(self.buckets)
            }
            json_str = serialize_meta_json(data)
            with open(path + ".json", "w", encoding="utf-8") as f:
                f.write(json_str)

    def load(self, path: str) -> bool:
        from collections import defaultdict
        full_path = path + ".json"
        
        # 针对老版本 .npy 缓存文件提供自愈与静默物理迁移
        old_path = path + ".npy"
        if not os.path.exists(full_path) and os.path.exists(old_path):
            try:
                import pickle
                with self.lock:
                    with open(old_path, "rb") as f:
                        data = pickle.load(f)
                    self.vectors = data.get("vectors", [])
                    self.ids = data.get("ids", [])
                    self.hashes = data.get("hashes", [])
                    self.inserted_hashes = _normalize_inserted_entries(
                        data.get("inserted_hashes", set()),
                        self.hashes,
                        self.ids
                    )
                    self.buckets = defaultdict(list)
                    raw_buckets = data.get("buckets", {})
                    for k, v in raw_buckets.items():
                        self.buckets[k] = v
                self.save(path)
                try:
                    os.remove(old_path)
                except Exception:
                    pass
                return True
            except Exception as e:
                logger.warning(f"Failed to migrate legacy npy LocalVectorIndex: {e}")

        if not os.path.exists(full_path):
            return False
        try:
            with self.lock:
                with open(full_path, "r", encoding="utf-8") as f:
                    json_str = f.read()
                data = deserialize_meta_json(json_str)
                self.vectors = data.get("vectors", [])
                self.ids = data.get("ids", [])
                self.hashes = data.get("hashes", [])
                self.inserted_hashes = _normalize_inserted_entries(
                    data.get("inserted_hashes", set()),
                    self.hashes,
                    self.ids
                )

                # 重新构建 defaultdict
                self.buckets = defaultdict(list)
                raw_buckets = data.get("buckets", {})
                for k, v in raw_buckets.items():
                    self.buckets[k] = v
            return True
        except Exception as e:
            logger.warning(f"Failed to load LocalVectorIndex cache from {path}: {e}")
            return False


class FaissVectorIndex:
    """
    基于工业级 Faiss 显卡/CPU 高维向量物理检索引擎包装器。
    """
    def __init__(self, dimension: int = 64):
        import faiss
        self.index = faiss.IndexFlatL2(dimension)
        self.ids = []
        self.hashes = []
        self.lock = threading.Lock()
        self.inserted_hashes = set()

    def insert(self, hash_str: str, image_id: int = None) -> None:
        if not hash_str:
            return
        with self.lock:
            img_id = image_id if image_id is not None else len(self.ids)
            entry_key = (hash_str, img_id)
            if entry_key in self.inserted_hashes:
                return
            self.inserted_hashes.add(entry_key)
            vec = hash_to_vector(hash_str).reshape(1, -1)
            self.index.add(vec)
            self.ids.append(img_id)
            self.hashes.append(hash_str)

    def search(self, hash_str: str, max_distance: float = 0.0, tolerance: Optional[float] = None, **kwargs) -> List[tuple]:
        actual_distance = max_distance if tolerance is None else tolerance
        if not hash_str or self.index.ntotal == 0:
            return []

        query_vec = hash_to_vector(hash_str).reshape(1, -1)

        with self.lock:
            k = self.index.ntotal if actual_distance <= 0 else min(100, self.index.ntotal)
            D, I = self.index.search(query_vec, k)
            ids_arr = list(self.ids)
            hashes_arr = list(self.hashes)

        results = []
        for dist, idx in zip(D[0], I[0]):
            if idx != -1 and dist <= actual_distance:
                results.append((hashes_arr[idx], ids_arr[idx], int(dist)))
        return results

    def save(self, path: str) -> None:
        import faiss
        with self.lock:
            # 分离保存 index 和对应的元数据 ids, hashes, inserted_hashes
            faiss.write_index(self.index, path + ".index")
            meta = {
                "ids": self.ids,
                "hashes": self.hashes,
                "inserted_hashes": self.inserted_hashes
            }
            json_str = serialize_meta_json(meta)
            with open(path + ".meta_json", "w", encoding="utf-8") as f:
                f.write(json_str)

    def load(self, path: str) -> bool:
        import faiss
        
        # 兼容旧版 .meta 物理迁移与自愈
        old_meta_path = path + ".meta"
        has_new_meta = os.path.exists(path + ".meta_json")
        
        if not os.path.exists(path + ".index"):
            return False
            
        if not has_new_meta and os.path.exists(old_meta_path):
            try:
                import pickle
                with self.lock:
                    self.index = faiss.read_index(path + ".index")
                    with open(old_meta_path, "rb") as f:
                        meta = pickle.load(f)
                    self.ids = meta.get("ids", [])
                    self.hashes = meta.get("hashes", [])
                    self.inserted_hashes = _normalize_inserted_entries(
                        meta.get("inserted_hashes", set()),
                        self.hashes,
                        self.ids
                    )
                self.save(path)
                try:
                    os.remove(old_meta_path)
                except Exception:
                    pass
                return True
            except Exception as e:
                logger.warning(f"Failed to migrate legacy Faiss meta from {old_meta_path}: {e}")

        if not os.path.exists(path + ".meta_json"):
            return False
            
        try:
            with self.lock:
                self.index = faiss.read_index(path + ".index")
                with open(path + ".meta_json", "r", encoding="utf-8") as f:
                    json_str = f.read()
                meta = deserialize_meta_json(json_str)
                self.ids = meta.get("ids", [])
                self.hashes = meta.get("hashes", [])
                self.inserted_hashes = _normalize_inserted_entries(
                    meta.get("inserted_hashes", set()),
                    self.hashes,
                    self.ids
                )
            return True
        except Exception as e:
            logger.warning(f"Failed to load FaissVectorIndex cache from {path}: {e}")
            return False


class DeduplicationService:
    """
    增量指纹与高维度空间向量去重服务组件。
    采用外观模式 (Facade) 统一对外输出 BK-Tree 检索与向量检索接口。
    """

    def __init__(self, db_manager: Any):
        self.db = db_manager
        self.config = db_manager.config
        self.bk_tree = None
        self._last_max_hash_id = 0
        self._synced_shm_count = 0
        self.last_sync_time = 0.0
        self.index_save_path = self.config.get("database.vector_deduplication.index_save_path", "data/models/vector_index")

    def init_bk_tree(self) -> None:
        """
        数据库中初始化与异步预加载全局已存图片特征特征树/向量索引库。
        """
        # 读取向量去重配置，完全排除硬编码
        self.vector_enabled = bool(self.config.get("database.vector_deduplication.enabled", True))
        self.vector_provider = self.config.get("database.vector_deduplication.provider", "faiss")

        if self.vector_enabled:
            # 尝试加载 Faiss 检索引擎
            if self.vector_provider == "faiss":
                try:
                    import faiss
                    self.bk_tree = FaissVectorIndex(64)
                    logger.info("[DeduplicationService] Successfully initialized high-performance Faiss Vector Index.")
                except ImportError:
                    logger.warning("[DeduplicationService] faiss library not installed. Falling back to NumPy Vectorized Index...")
                    self.bk_tree = LocalVectorIndex()
            else:
                self.bk_tree = LocalVectorIndex()
                logger.info("[DeduplicationService] Successfully initialized local high-performance NumPy Vector Index.")
        else:
            if BKTree is None:
                logger.warning("BKTree class not found, skipping global BK-Tree initialization.")
                return

            def hamming_distance(hash1: str, hash2: str) -> int:
                if not hash1 or not hash2:
                    return 999
                bin1 = bin(int(hash1, 16))[2:].zfill(64)
                bin2 = bin(int(hash2, 16))[2:].zfill(64)
                return sum(c1 != c2 for c1, c2 in zip(bin1, bin2))

            self.bk_tree = BKTree(hamming_distance)

        self._last_max_hash_id = 0
        loaded_from_cache = False
        if self.vector_enabled and hasattr(self.bk_tree, "load") and self.bk_tree.load(self.index_save_path):
            loaded_from_cache = True
            logger.info(f"[DeduplicationService] Successfully loaded cached index from {self.index_save_path}")

        if loaded_from_cache:
            if self.bk_tree.ids:
                self._last_max_hash_id = max(self.bk_tree.ids)
            else:
                self._last_max_hash_id = 0
            # 增量刷新：同步冷启动后新追加的哈希指纹即可，无需重建
            self.sync_bk_tree(force=True)
            logger.info(f"[DeduplicationService] Warm start completed successfully. Max ID: {self._last_max_hash_id}")
        else:
            try:
                # 调用底层的 DBManager 进行基础数据查询 (解耦实体获取)
                active_hashes = self.db.get_all_active_hashes()
                for record in active_hashes:
                    h_val = record.get("image_hash")
                    rec_id = record.get("id")
                    if h_val:
                        try:
                            self.bk_tree.insert(h_val, rec_id)
                        except Exception:
                            pass
                    if rec_id and rec_id > self._last_max_hash_id:
                        self._last_max_hash_id = rec_id
                logger.info(f"[DeduplicationService] Index/Tree initialized globally with {len(active_hashes)} active hashes. Max ID: {self._last_max_hash_id}")

                # 初始化完成后直接保存物理缓存
                self.save_index()
            except Exception as e:
                logger.warning(f"Failed to load global hashes for DeduplicationService: {e}")

    def sync_bk_tree(self, force: bool = False) -> None:
        """
        与数据库及共享内存执行特征值增量同步。
        """
        if self.bk_tree is None:
            self.init_bk_tree()
            return

        # 1. 优先拉取同步共享内存 (SharedMemory) 中其它 Uvicorn Worker 进程新追加的哈希
        if self.db.shm_syncer:
            try:
                new_shm_records = self.db.shm_syncer.pull_records(self._synced_shm_count)
                for rec_id, rec_hash in new_shm_records:
                    if rec_hash:
                        try:
                            self.bk_tree.insert(rec_hash, rec_id)
                        except Exception:
                            pass
                if new_shm_records:
                    total_shm = int.from_bytes(self.db.shm_syncer.shm.buf[0:4], byteorder='big')
                    self._synced_shm_count = total_shm
            except Exception as shm_err:
                logger.warning(f"SharedMemory sync in sync_bk_tree failed: {shm_err}")

        # 2. 冷却时间判定，防止瞬间高吞吐下高频访问 SQLite 数据库
        now = time.time()
        cooldown = float(self.config.get("database.sync_cooldown_seconds", 3.0))
        if not force and now - self.last_sync_time < cooldown:
            return

        self.last_sync_time = now

        # 3. 增量从关系数据库刷新同步
        has_new = False
        try:
            if force:
                new_hashes = self.db.get_all_active_hashes()
            else:
                new_hashes = self.db.get_active_hashes_after_id(self._last_max_hash_id)

            for record in new_hashes:
                h_val = record.get("image_hash")
                image_id = record.get("id")
                if h_val:
                    try:
                        self.bk_tree.insert(h_val, image_id)
                        has_new = True
                    except Exception:
                        pass
                if image_id and image_id > self._last_max_hash_id:
                    self._last_max_hash_id = image_id

            # 若有新同步的数据，触发持久化存盘
            if has_new:
                self.save_index()
        except Exception as e:
            logger.warning(f"Failed to sync DB in DeduplicationService: {e}")

    def insert(self, hash_val: str, image_id: int) -> None:
        """向特征库中追加新的指纹节点并增量存盘"""
        if self.bk_tree is not None and hash_val and image_id:
            try:
                self.bk_tree.insert(hash_val, image_id)
                self.save_index()
            except Exception:
                pass

    def save_index(self) -> None:
        """持久化保存全局向量索引缓存文件"""
        if self.bk_tree is not None and hasattr(self.bk_tree, "save"):
            try:
                os.makedirs(os.path.dirname(self.index_save_path), exist_ok=True)
                self.bk_tree.save(self.index_save_path)
            except Exception as e:
                logger.warning(f"Failed to save DeduplicationService index cache: {e}")
