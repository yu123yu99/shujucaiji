import threading
import gc
from collections import OrderedDict
from typing import Any
from src.config.config_manager import ConfigManager

class ModelPool:
    """
    模型实例全局缓存池（单例模式）。
    引入 LRU (最近最少使用) 淘汰机制，并与 ConfigManager 配合读取 models.local.pool_max_size 配置，
    防止多模型高频上传切换时膨胀引起显存溢出 (OOM) 或物理内存泄露。
    """
    _instance = None
    _pool: OrderedDict = OrderedDict()
    _lock = threading.Lock()
    
    def __new__(cls, *args, **kwargs):
        if not cls._instance:
            with cls._lock:
                if not cls._instance:
                    cls._instance = super(ModelPool, cls).__new__(cls)
        return cls._instance
        
    def get_model(self, model_key: str, creator_fn) -> Any:
        """
        根据唯一键获取模型适配器实例。
        如果命中缓存，则将该项移到末尾 (表示最新使用)；
        若未命中，则调用 creator_fn 实例化，并在超出 pool_max_size 时淘汰最久未使用的模型。
        """
        # 1. 快速检查已有的模型（无锁读取以提升并发吞吐）
        if model_key in self._pool:
            with self._lock:
                if model_key in self._pool:
                    self._pool.move_to_end(model_key)
                    return self._pool[model_key]
            
        with self._lock:
            # 2. 双重锁定判定
            if model_key in self._pool:
                self._pool.move_to_end(model_key)
                return self._pool[model_key]
                
            model_instance = creator_fn()
            
            # 3. 动态从全局配置文件读取容量上限 (如 pool_max_size)，杜绝硬编码
            config = ConfigManager()
            max_size = config.get("models.local.pool_max_size", 2)
            
            # 4. 容量检查与最近最少使用 (LRU) 淘汰
            while len(self._pool) >= max_size and self._pool:
                old_key, old_model = self._pool.popitem(last=False)
                self._release_model_resources(old_model)
                
            self._pool[model_key] = model_instance
            return model_instance
            
    def _release_model_resources(self, model: Any):
        """
        显式释放废弃模型底层的硬件资源（PyTorch 显存、ONNX Runtime 会话等）。
        """
        if model is None:
            return
            
        # 检查是否有显式关闭的方法并执行 (如 InferenceSession 等)
        for method_name in ("close", "release", "destroy"):
            if hasattr(model, method_name) and callable(getattr(model, method_name)):
                try:
                    getattr(model, method_name)()
                except Exception:
                    pass
        
        # 检查 ONNX 适配器内部的 session 对象
        if hasattr(model, "session"):
            session = getattr(model, "session")
            if hasattr(session, "close") and callable(session.close):
                try:
                    session.close()
                except Exception:
                    pass

        # 清理对象指针并触发垃圾回收
        del model
        gc.collect()
        
        # 释放 PyTorch 显存缓存
        try:
            import torch
            if torch.cuda.is_available():
                torch.cuda.empty_cache()
        except ImportError:
            pass

    def clear(self):
        """清除缓存池所有加载的模型"""
        with self._lock:
            # 清理时也要释放资源
            while self._pool:
                _, model = self._pool.popitem(last=False)
                self._release_model_resources(model)
            self._pool.clear()
