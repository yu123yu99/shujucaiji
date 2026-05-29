#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
DeduplicationService (去重服务核心模块)
遵循 SOLID 单一职责原则 (SRP) 与依赖注入设计。
专门独立管理 BK-Tree 空间指纹树、多进程共享内存哈希同步以及去重判定逻辑。
"""
import os
import time
from typing import List, Dict, Any, Optional

try:
    from src.processor.data_cleaner import BKTree
except ImportError:
    BKTree = None


class DeduplicationService:
    """
    增量指纹去重服务组件。
    从上帝类 DBManager 中解耦而来，专门承载 BK-Tree 指纹索引与共享内存同步职责。
    """
    
    def __init__(self, db_manager: Any):
        self.db = db_manager
        self.config = db_manager.config
        self.bk_tree = None
        self._last_max_hash_id = 0
        self._synced_shm_count = 0
        self.last_sync_time = 0.0

    def init_bk_tree(self) -> None:
        """
        数据库中初始化与异步预加载全局已存图片特征哈希的 BK-Tree 空间索引。
        """
        if BKTree is None:
            print("Warning: BKTree class not found, skipping global BK-Tree initialization.")
            return

        def hamming_distance(hash1: str, hash2: str) -> int:
            if not hash1 or not hash2:
                return 999
            bin1 = bin(int(hash1, 16))[2:].zfill(64)
            bin2 = bin(int(hash2, 16))[2:].zfill(64)
            return sum(c1 != c2 for c1, c2 in zip(bin1, bin2))

        self.bk_tree = BKTree(hamming_distance)
        self._last_max_hash_id = 0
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
            print(f"[DeduplicationService] BK-Tree initialized globally with {len(active_hashes)} active hashes. Max ID: {self._last_max_hash_id}")
        except Exception as e:
            print(f"Warning: Failed to load global hashes for BK-Tree: {e}")

    def sync_bk_tree(self, force: bool = False) -> None:
        """
        与数据库及共享内存执行哈希值增量同步。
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
                print(f"Warning: SharedMemory sync in sync_bk_tree failed: {shm_err}")

        # 2. 冷却时间判定，防止瞬时高吞吐下高频访问 SQLite 数据库
        now = time.time()
        cooldown = float(self.config.get("database.sync_cooldown_seconds", 3.0))
        if not force and now - self.last_sync_time < cooldown:
            return

        self.last_sync_time = now
        
        # 3. 增量从关系数据库刷新同步
        try:
            new_hashes = self.db.get_active_hashes_after_id(self._last_max_hash_id)
            for record in new_hashes:
                h_val = record.get("image_hash")
                image_id = record.get("id")
                if h_val:
                    try:
                        self.bk_tree.insert(h_val, image_id)
                    except Exception:
                        pass
                if image_id and image_id > self._last_max_hash_id:
                    self._last_max_hash_id = image_id
        except Exception as e:
            print(f"Warning: Failed to sync BK-Tree from DB in DeduplicationService: {e}")

    def insert(self, hash_val: str, image_id: int) -> None:
        """向指纹空间树中追加新的节点，在单张资产入库时由 Repository 调用"""
        if self.bk_tree is not None and hash_val and image_id:
            try:
                self.bk_tree.insert(hash_val, image_id)
            except Exception:
                pass
