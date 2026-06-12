import { useEffect, useRef, useState } from 'react';
import { createAuthenticatedWebSocket } from '../config/websocket';

/**
 * 3D 标注多人协作同步与分布式实体排他锁控制 Hook
 */
export function useLidarCollaboration({
  imageId,
  myUsername,
  showToast,
  setBoxPos,
  setBoxSize,
  setBoxYaw,
  threeRef,
  setIsDragging
}) {
  const [lockedBBoxes, setLockedBBoxes] = useState({});
  const [isLockedByOther, setIsLockedByOther] = useState(false);
  const [lockedByUsername, setLockedByUsername] = useState('');
  const wsRef = useRef(null);

  useEffect(() => {
    if (!imageId) return;

    const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    const wsUrl = `${protocol}//${window.location.host}/ws`;
    const ws = createAuthenticatedWebSocket(wsUrl);
    wsRef.current = ws;

    ws.onopen = () => {
      console.log("[Collaboration WS] WebSocket channel connected successfully.");
      const pingInterval = setInterval(() => {
        if (ws.readyState === WebSocket.OPEN) {
          ws.send(JSON.stringify({ event: 'ping' }));
        }
      }, 20000);
      ws._pingInterval = pingInterval;
    };

    ws.onmessage = (event) => {
      try {
        const msg = JSON.parse(event.data);
        if (msg.image_id !== parseInt(imageId)) return;

        // 处理加锁失败事件
        if (msg.event === 'lock_failed') {
          const lockedBy = msg.locked_by || 'Other';
          setLockedBBoxes(prev => ({ ...prev, [msg.box_id]: lockedBy }));
          if (msg.box_id === 'default_box') {
            setIsLockedByOther(true);
            setLockedByUsername(lockedBy);
            showToast(`⚠️ 抢锁失败！标注员 ${lockedBy} 已提前占有该实体的分布式租约锁`, "warning");

            threeRef.current.selectedAxis = null;
            threeRef.current.activeViewType = null;
            setIsDragging(false);
            if (threeRef.current.initialBoxPos) setBoxPos({ ...threeRef.current.initialBoxPos });
            if (threeRef.current.initialBoxSize) setBoxSize({ ...threeRef.current.initialBoxSize });
            if (threeRef.current.initialBoxYaw !== undefined) setBoxYaw(threeRef.current.initialBoxYaw);
          }
          return;
        }

        if (msg.username === myUsername) return;

        if (msg.event === 'lock_bbox_entity') {
          const bId = msg.box_id || 'default_box';
          setLockedBBoxes(prev => ({ ...prev, [bId]: msg.username }));
          if (bId === 'default_box') {
            setIsLockedByOther(true);
            setLockedByUsername(msg.username);
            showToast(`🔒 标注员 ${msg.username} 正在编辑此帧，该实体锁已被抢占`, "info");
          }
        } else if (msg.event === 'unlock_bbox_entity') {
          const bId = msg.box_id || 'default_box';
          setLockedBBoxes(prev => {
            const next = { ...prev };
            delete next[bId];
            return next;
          });
          if (bId === 'default_box') {
            setIsLockedByOther(false);
            setLockedByUsername('');
            showToast(`🔓 实体锁定已解除，您可以继续编辑`, "success");
          }
        } else if (msg.event === 'lock_bbox') {
          setIsLockedByOther(true);
          setLockedByUsername(msg.username);
          showToast(`🔒 标注员 ${msg.username} 正在编辑此帧，当前已被临时锁定`, "info");
        } else if (msg.event === 'unlock_bbox') {
          setIsLockedByOther(false);
          setLockedByUsername('');
          showToast(`🔓 协作锁定已解除，您可以继续编辑`, "success");
        } else if (msg.event === 'move_bbox') {
          if (msg.box_pos) setBoxPos(msg.box_pos);
          if (msg.box_size) setBoxSize(msg.box_size);
          if (msg.box_yaw !== undefined) setBoxYaw(msg.box_yaw);
        }
      } catch (err) {
        console.error("[Collaboration WS] Error handling collaborative message:", err);
      }
    };

    ws.onclose = () => {
      console.log("[Collaboration WS] WebSocket disconnected.");
      if (ws._pingInterval) clearInterval(ws._pingInterval);
    };

    return () => {
      if (ws._pingInterval) clearInterval(ws._pingInterval);
      ws.close();
      setIsLockedByOther(false);
      setLockedByUsername('');
    };
  }, [imageId, myUsername, setBoxPos, setBoxSize, setBoxYaw, setIsDragging, showToast, threeRef]);

  const sendBBoxMovement = (boxPos, boxSize, boxYaw) => {
    if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify({
        event: 'move_bbox',
        image_id: parseInt(imageId),
        box_pos: boxPos,
        box_size: boxSize,
        box_yaw: boxYaw,
        username: myUsername
      }));
    }
  };

  const lockBBoxEntity = () => {
    if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify({
        event: 'lock_bbox_entity',
        image_id: parseInt(imageId),
        box_id: 'default_box',
        username: myUsername
      }));
    }
  };

  const unlockBBoxEntity = () => {
    if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify({
        event: 'unlock_bbox_entity',
        image_id: parseInt(imageId),
        box_id: 'default_box',
        username: myUsername
      }));
    }
  };

  return {
    lockedBBoxes,
    isLockedByOther,
    lockedByUsername,
    sendBBoxMovement,
    lockBBoxEntity,
    unlockBBoxEntity,
    wsRef
  };
}
