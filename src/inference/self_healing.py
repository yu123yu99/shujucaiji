#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
SOLID Inference Adapter Self-Healing and Timeout Circuit Breaker
- SRP: Handles only timeout control, exception catch and WS Toast alert broadcasting.
- OCP: Decorates or wrappers any inference adapters without changing their architectures.
- Configuration-Driven: Dynamically reads warning flags and targets from global config.
"""
import logging
import asyncio
from concurrent.futures import ThreadPoolExecutor, TimeoutError
from typing import Callable, Any, Dict
from src.api.websocket_manager import WebSocketConnectionManager

logger = logging.getLogger(__name__)

class InferenceSelfHealingExecutor:
    """
    推理适配器自愈与超时熔断执行器。
    使用共享 ThreadPoolExecutor 监控 CPU 密集型/阻碍型 ONNX 推理，
    并在超时或运行时崩溃发生时触发自愈，返回静态兜底模板并广播全局警告 Toast。
    """
    _executor = ThreadPoolExecutor(max_workers=4)  # 共享轻量线程池用于限制和保护

    @classmethod
    def execute_with_fallback(
        cls,
        func: Callable[..., Any],
        args: tuple,
        kwargs: dict,
        timeout: float,
        fallback_value: Any,
        warning_msg: str = "模型推理超时，已自动退化至静态兜底模板。"
    ) -> Any:
        """
        带超时限制的通用自愈推理执行方法。
        Args:
            func (Callable): 要执行的推理底层函数
            args (tuple): 位置参数
            kwargs (dict): 关键字参数
            timeout (float): 超时熔断阈值（秒）
            fallback_value (Any): 超时或崩溃后的静态兜底返回值
            warning_msg (str): 推送给前端的警告消息
        """
        future = cls._executor.submit(func, *args, **kwargs)
        try:
            return future.result(timeout=timeout)
        except TimeoutError:
            logger.warning(f"Model inference execution timed out after {timeout} seconds. Initiating fallback.")
            cls._send_toast_warning(warning_msg)
            return fallback_value
        except Exception as e:
            logger.error(f"Model inference execution crashed with exception: {e}. Initiating fallback.")
            cls._send_toast_warning(f"模型推理引擎运行崩溃: {str(e)}，已自动安全退避。")
            return fallback_value

    @classmethod
    def _send_toast_warning(cls, msg: str):
        """
        通过 WebSocketConnectionManager 异步广播 Toast 警告，通知所有前端标注器
        """
        try:
            ws_manager = WebSocketConnectionManager()
            payload = {
                "type": "warning_toast",
                "message": msg
            }

            # 安全触发广播：检测当前是否有正在运行的 Event Loop
            loop = None
            try:
                loop = asyncio.get_event_loop()
            except RuntimeError:
                pass

            if loop and loop.is_running():
                asyncio.run_coroutine_threadsafe(ws_manager.broadcast(payload), loop)
            else:
                # 针对非 async 上下文新建临时 Loop 执行
                new_loop = asyncio.new_event_loop()
                try:
                    new_loop.run_until_complete(ws_manager.broadcast(payload))
                finally:
                    new_loop.close()
        except Exception as e:
            logger.error(f"Failed to broadcast self-healing warning toast via WebSocket: {e}")
