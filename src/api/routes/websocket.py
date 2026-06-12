#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
WebSocket 协作通信接口路由模块。
实现多人协作标注的细粒度锁定、事件同步与心跳链路，彻底从 main.py 解耦。
符合 SOLID 原则的单一职责（SRP）与接口隔离（ISP）原则。
"""
import json
from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from src.api.websocket_manager import WebSocketConnectionManager
from src.security.auth import authorize_websocket

router = APIRouter()

@router.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    """
    WebSocket 连接端点路由。
    通过 WebSocketConnectionManager 负责多人协作状态的心跳维护、实体锁定与协作事件秒级强推广播。
    """
    manager = WebSocketConnectionManager()
    try:
        subprotocol = authorize_websocket(websocket, websocket.app.state.config)
    except Exception:
        await websocket.close(code=4401)
        return
    await manager.connect(websocket, subprotocol=subprotocol)
    try:
        while True:
            # 保持连接，接收任何可能的客户端消息，但以心跳或广播通知为主
            data = await websocket.receive_text()
            # 收到心跳可以原样返回 (Ping-Pong 链路保活)
            msg = json.loads(data)
            event_type = msg.get("event")

            if event_type == "ping":
                await websocket.send_text(json.dumps({"event": "pong"}))
            elif event_type == "lock_bbox_entity":
                try:
                    image_id = int(msg.get("image_id"))
                    box_id = str(msg.get("box_id", "default_box"))
                    username = str(msg.get("username"))

                    success, owner = manager.try_acquire_entity_lock(image_id, box_id, username, websocket)
                    if success:
                        await manager.broadcast({
                            "event": "lock_bbox_entity",
                            "image_id": image_id,
                            "box_id": box_id,
                            "username": username
                        })
                    else:
                        await websocket.send_text(json.dumps({
                            "event": "lock_failed",
                            "image_id": image_id,
                            "box_id": box_id,
                            "locked_by": owner
                        }))
                except Exception as ex:
                    print(f"[WebSocket Lock Entity Error] {ex}")
            elif event_type == "unlock_bbox_entity":
                try:
                    image_id = int(msg.get("image_id"))
                    box_id = str(msg.get("box_id", "default_box"))
                    username = str(msg.get("username"))

                    manager.release_entity_lock(image_id, box_id, username)
                    await manager.broadcast({
                        "event": "unlock_bbox_entity",
                        "image_id": image_id,
                        "box_id": box_id,
                        "username": username
                    })
                except Exception as ex:
                    print(f"[WebSocket Unlock Entity Error] {ex}")
            elif event_type in ["lock_bbox", "unlock_bbox", "move_bbox"]:
                # 协作事件秒级强推广播
                await manager.broadcast(msg)
    except WebSocketDisconnect:
        manager.disconnect(websocket)
    except Exception as ws_err:
        print(f"[WebSocket Error] An exception occurred: {ws_err}")
        manager.disconnect(websocket)
