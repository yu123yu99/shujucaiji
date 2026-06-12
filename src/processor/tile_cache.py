import collections
import threading

class LRUTileCache:
    """
    高清大图瓦片金字塔的内存 LRU 缓存管理器。
    使用线程安全的 OrderedDict 构建，确保高并发标注下的稳定与毫秒级读取速度。
    """
    def __init__(self):
        self.cache = collections.OrderedDict()
        self.lock = threading.Lock()

    def get(self, key: str) -> bytes:
        """
        获取缓存的瓦片数据二进制流
        """
        with self.lock:
            if key in self.cache:
                value = self.cache.pop(key)
                self.cache[key] = value
                return value
            return None

    def set(self, key: str, value: bytes, max_size: int):
        """
        将裁剪完成的瓦片写入内存缓存中，并在超出最大容量 max_size 时启动 LRU 淘汰驱逐最久未使用的瓦片
        """
        with self.lock:
            if key in self.cache:
                self.cache.pop(key)
            self.cache[key] = value

            # LRU 驱逐超期项
            while len(self.cache) > max_size:
                self.cache.popitem(last=False)

    def clear(self):
        """
        清空缓存
        """
        with self.lock:
            self.cache.clear()

# 单例模式
tile_cache_manager = LRUTileCache()
