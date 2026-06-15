#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
WebSocketConnectionManager (多人实时标定协作锁秒级强推通知网关)
管理全量在线标注客户端的 WebSocket 双向长连接，并在发生加锁、解锁或标注持久化保存时，
执行秒级异步强推广播，解决信息真空期难题，彻底杜绝多人协作冲突。
"""
from fastapi import WebSocket
from typing import List, Dict, Any
import json
import time
import datetime
from src.config.redis_client import get_redis_client, is_physical_redis_connected
from src.config.config_manager import ConfigManager
from src.db.db_manager import DBManager
from src.db.models import EntityLockModel

class WebSocketConnectionManager:
    """
    WebSocket 连接管理器（单例模式，保障全局一致性）
    """
    _instance = None

    def __new__(cls, *args, **kwargs):
        if not cls._instance:
            cls._instance = super(WebSocketConnectionManager, cls).__new__(cls, *args, **kwargs)
            cls._instance.active_connections = []
            cls._instance.entity_locks = {} # 内存中的行级锁备用降级字典
            cls._instance._main_loop = None
        return cls._instance

    async def connect(self, websocket: WebSocket, subprotocol: str = None):
        """
        接受客户端握手并维持长连接
        """
        import asyncio
        await websocket.accept(subprotocol=subprotocol)
        self.active_connections.append(websocket)
        try:
            self._main_loop = asyncio.get_running_loop()
        except Exception:
            pass
        print(f"[WebSocket Gateway] New client connected. Total online: {len(self.active_connections)}")

    def disconnect(self, websocket: WebSocket):
        """
        当客户端断开连接时，安全回收句柄，并释放其持有的所有锁，防止协作死锁
        """
        self.release_all_locks_for_connection(websocket)
        if websocket in self.active_connections:
            self.active_connections.remove(websocket)
            print(f"[WebSocket Gateway] Client disconnected. Total online: {len(self.active_connections)}")

    def broadcast_sync(self, message: Dict[str, Any]):
        """
        同步环境下的线程安全广播。
        利用主 asyncio 事件循环将广播任务调度至主线程执行，防止跨线程协作中阻塞。
        """
        import asyncio
        if hasattr(self, "_main_loop") and self._main_loop and self._main_loop.is_running():
            asyncio.run_coroutine_threadsafe(self.broadcast(message), self._main_loop)
        else:
            try:
                loop = asyncio.get_running_loop()
                loop.create_task(self.broadcast(message))
            except RuntimeError:
                pass

    async def broadcast(self, message: Dict[str, Any]):
        """
        向所有在线标注员进行秒级无感强推广播
        """
        payload = json.dumps(message, ensure_ascii=False)
        disconnected_sockets = []

        for connection in self.active_connections:
            try:
                await connection.send_text(payload)
            except Exception as e:
                print(f"[WebSocket Gateway] Failed to push message to a client: {e}")
                # 标记该连接已失效，待广播结束后统一清理，防止僵尸连接挂死
                disconnected_sockets.append(connection)

        # 清理已断开的连接
        for dead_ws in disconnected_sockets:
            self.disconnect(dead_ws)

    def try_acquire_entity_lock(self, image_id: int, box_id: str, username: str, websocket: WebSocket) -> tuple:
        """
        尝试抢占 3D BBox 细粒度实体锁。
        支持 Redis 分布式租约锁（Lease Lock），若 Redis 离线则降级为数据库 EntityLockModel 锁，最后 fallback 到本地内存锁。
        """
        redis_client = get_redis_client()
        lock_key = f"lock:image:{image_id}:box:{box_id}"

        # 1. 优先使用 Redis 行级分布式租约锁 (TTL 30秒)
        if is_physical_redis_connected():
            try:
                # 尝试设置锁，若不存在 (nx=True) 或者是自己已经持有该锁，则设置成功
                current_owner = redis_client.get(lock_key)
                if current_owner is not None:
                    current_owner = current_owner.decode('utf-8')
                    if current_owner == username:
                        # 续租
                        redis_client.expire(lock_key, 30)
                        return True, username
                    else:
                        return False, current_owner
                else:
                    acquired = redis_client.set(lock_key, username, ex=30, nx=True)
                    if acquired:
                        return True, username
                    else:
                        owner = redis_client.get(lock_key)
                        owner_str = owner.decode('utf-8') if owner else username
                        return False, owner_str
            except Exception as e:
                print(f"[WebSocket Lock] Redis distributed lock error: {e}. Falling back to database lock.")

        # 2. 降级为数据库分布式协同锁 (适用于集群多节点)
        try:
            config = ConfigManager()
            db = DBManager(config)
            with db.session_scope() as session:
                now = datetime.datetime.utcnow()
                lock_record = session.query(EntityLockModel).filter(
                    EntityLockModel.image_id == image_id,
                    EntityLockModel.box_id == box_id
                ).first()

                if lock_record:
                    if lock_record.locked_by == username:
                        # 续租
                        lock_record.locked_at = now
                        return True, username
                    else:
                        # 超时判定 (30秒)
                        if (now - lock_record.locked_at).total_seconds() > 30.0:
                            lock_record.locked_by = username
                            lock_record.locked_at = now
                            return True, username
                        return False, lock_record.locked_by
                else:
                    # 插入锁
                    new_lock = EntityLockModel(
                        image_id=image_id,
                        box_id=box_id,
                        locked_by=username,
                        locked_at=now
                    )
                    session.add(new_lock)
                    return True, username
        except Exception as db_lock_err:
            print(f"[WebSocket Lock] Database backup lock error: {db_lock_err}. Falling back to memory lock.")

        # 3. 降级自愈使用内存行级锁
        key = (image_id, box_id)
        if key in self.entity_locks:
            lock_info = self.entity_locks[key]
            # 校验原持有者是否还在连接池中，不在则代表已离线闪退，允许夺取
            if lock_info["websocket"] in self.active_connections:
                if lock_info["username"] == username:
                    # 续租更新时间
                    lock_info["time"] = time.time()
                    return True, username
                else:
                    # 租约超时判定 (30秒)
                    if time.time() - lock_info["time"] > 30.0:
                        self.entity_locks[key] = {
                            "username": username,
                            "websocket": websocket,
                            "time": time.time()
                        }
                        return True, username
                    return False, lock_info["username"]

        self.entity_locks[key] = {
            "username": username,
            "websocket": websocket,
            "time": time.time()
        }
        return True, username

    def release_entity_lock(self, image_id: int, box_id: str, username: str) -> None:
        """释放指定实体的锁"""
        redis_client = get_redis_client()
        lock_key = f"lock:image:{image_id}:box:{box_id}"

        # 1. 优先释放 Redis 锁
        if is_physical_redis_connected():
            try:
                owner = redis_client.get(lock_key)
                if owner and owner.decode('utf-8') == username:
                    redis_client.delete(lock_key)
            except Exception as e:
                print(f"[WebSocket Lock] Redis delete lock error: {e}")

        # 2. 降级释放数据库锁
        try:
            config = ConfigManager()
            db = DBManager(config)
            with db.session_scope() as session:
                lock_record = session.query(EntityLockModel).filter(
                    EntityLockModel.image_id == image_id,
                    EntityLockModel.box_id == box_id,
                    EntityLockModel.locked_by == username
                ).first()
                if lock_record:
                    session.delete(lock_record)
        except Exception as db_lock_err:
            print(f"[WebSocket Lock] Database release lock error: {db_lock_err}")

        # 3. 释放内存锁
        key = (image_id, box_id)
        if key in self.entity_locks:
            if self.entity_locks[key]["username"] == username:
                del self.entity_locks[key]

    def release_all_locks_for_connection(self, websocket: WebSocket) -> None:
        """客户端断线时，一键释放其持有的全部实体锁"""
        # A. 清理内存锁
        keys_to_delete = []
        for key, lock_info in self.entity_locks.items():
            if lock_info["websocket"] == websocket:
                keys_to_delete.append((key, lock_info["username"]))

        # B. 释放内存锁
        for key_tuple, _ in keys_to_delete:
            if key_tuple in self.entity_locks:
                del self.entity_locks[key_tuple]

        # C. 顺带清理 Redis
        redis_client = get_redis_client()
        redis_connected = is_physical_redis_connected()

        for (image_id, box_id), username in keys_to_delete:
            if redis_connected:
                try:
                    lock_key = f"lock:image:{image_id}:box:{box_id}"
                    owner = redis_client.get(lock_key)
                    if owner and owner.decode('utf-8') == username:
                        redis_client.delete(lock_key)
                except Exception:
                    pass

        # D. 顺带清理数据库锁
        if keys_to_delete:
            try:
                config = ConfigManager()
                db = DBManager(config)
                with db.session_scope() as session:
                    for (image_id, box_id), username in keys_to_delete:
                        lock_record = session.query(EntityLockModel).filter(
                            EntityLockModel.image_id == image_id,
                            EntityLockModel.box_id == box_id,
                            EntityLockModel.locked_by == username
                        ).first()
                        if lock_record:
                            session.delete(lock_record)
            except Exception as db_lock_err:
                print(f"[WebSocket Lock] Database batch release lock error: {db_lock_err}")
