import { useEffect, useRef } from 'react';
import { createAuthenticatedWebSocket } from '../config/websocket';

/**
 * 实时多人协作防冲突 WebSocket 自定义 Hook
 * @param {Function} onLockChange 协作锁变更时的回调函数（用于刷新图片列表等）
 */
export function useWebSocket(onLockChange) {
  const socketRef = useRef(null);
  const reconnectTimeoutRef = useRef(null);
  const pingIntervalRef = useRef(null);

  useEffect(() => {
    const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    // 本地开发或生产环境自适应
    const wsUrl = `${protocol}//${window.location.host}/ws`;

    function connectWs() {
      try {
        const socket = createAuthenticatedWebSocket(wsUrl);
        socketRef.current = socket;

        socket.onopen = () => {
          console.log("[WebSocket] Collaborative lock gateway channel connected.");
          pingIntervalRef.current = setInterval(() => {
            if (socketRef.current && socketRef.current.readyState === WebSocket.OPEN) {
              socketRef.current.send(JSON.stringify({ event: "ping" }));
            }
          }, 15000);
        };

        socket.onmessage = (event) => {
          try {
            const data = JSON.parse(event.data);

            // 派发全局自定义事件，使任意 React 页面均可捕获实时进度事件，彻底解耦
            window.dispatchEvent(new CustomEvent('platform_ws_event', { detail: data }));

            if (["image_locked", "image_unlocked", "image_saved"].includes(data.event)) {
              console.log(`[WebSocket] Received lock change event: ${data.event}, image_id: ${data.image_id}. Hot-reloading...`);
              if (typeof onLockChange === 'function') {
                onLockChange(data);
              }
            }
          } catch (err) {
            // ignore non-json
          }
        };

        socket.onclose = () => {
          if (pingIntervalRef.current) {
            clearInterval(pingIntervalRef.current);
          }
          // 5秒后退避自适应断线重连，防御网络瞬间抖动
          reconnectTimeoutRef.current = setTimeout(connectWs, 5000);
        };

        socket.onerror = () => {
          if (socketRef.current) {
            socketRef.current.close();
          }
        };
      } catch (e) {
        console.error("Failed to setup WebSocket connection:", e);
      }
    }

    connectWs();

    return () => {
      if (socketRef.current) {
        socketRef.current.close();
      }
      if (pingIntervalRef.current) {
        clearInterval(pingIntervalRef.current);
      }
      if (reconnectTimeoutRef.current) {
        clearTimeout(reconnectTimeoutRef.current);
      }
    };
  }, [onLockChange]);
}
