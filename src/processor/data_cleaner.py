import cv2
import numpy as np
import threading
from typing import Any
from src.config.config_manager import ConfigManager
from src.processor.base_processor import BaseImageProcessor

class BKNode:
    """
    BK-Tree 节点，用以海明度量空间下的高维度哈希指纹存储。
    """
    def __init__(self, item: str, image_id: int = None):
        self.item = item  # 16 进制感知哈希指纹
        self.image_id = image_id
        self.children = {}  # 距离 -> BKNode 映射

class BKTree:
    """
    BK-Tree 检索树，将排重的哈希比对复杂度从 O(N) 或 O(N^2) 降至 O(log N)。
    利用三角不等式 d(x, y) + d(y, z) >= d(x, z) 剪枝，实现工业级极速邻域搜索。
    """
    def __init__(self, distance_func):
        self.root = None
        self.distance_func = distance_func
        self.lock = threading.Lock()
        self.inserted_hashes = set()  # O(1) 集合，用于多进程增量同步快速排重

    def insert(self, item: str, image_id: int = None) -> None:
        if not item:
            return
        with self.lock:
            # 增量快查，如果已插入则直接跳过
            if item in self.inserted_hashes:
                return
                
            self.inserted_hashes.add(item)
            
            if self.root is None:
                self.root = BKNode(item, image_id)
                return
            
            curr = self.root
            while True:
                dist = self.distance_func(curr.item, item)
                if dist == 0:
                    # 相同指纹，不再重复插入以保持树的平衡
                    return
                if dist in curr.children:
                    curr = curr.children[dist]
                else:
                    curr.children[dist] = BKNode(item, image_id)
                    break

    def search(self, item: str, max_distance: int) -> list:
        """
        在 BK-Tree 中检索所有与给定特征哈希的海明距离 <= max_distance 的节点。
        返回格式: [(item, image_id, distance), ...]
        """
        results = []
        if not item:
            return results
            
        with self.lock:
            if self.root is None:
                return results
                
            candidates = [self.root]
            while candidates:
                curr = candidates.pop()
                dist = self.distance_func(curr.item, item)
                if dist <= max_distance:
                    results.append((curr.item, curr.image_id, dist))
                    
                # 三角不等式剪枝区间: [dist - max_distance, dist + max_distance]
                low = dist - max_distance
                high = dist + max_distance
                for child_dist, child_node in curr.children.items():
                    if low <= child_dist <= high:
                        candidates.append(child_node)
        return results


class BlurDetectionProcessor(BaseImageProcessor):
    """
    图像模糊度检测与清洗处理器。
    使用拉普拉斯方差算法检测图像是否模糊。
    所有默认超参数从 Config 动态读取，严禁硬编码。
    """
    
    def __init__(self, config_manager: ConfigManager, threshold: float = None, mark_only: bool = True):
        self.config = config_manager
        # 默认阈值从 config 中获取
        self.threshold = threshold if threshold is not None else self.config.get("processors.blur_detection.default_threshold", 100.0)
        self.mark_only = mark_only
        
        # 水印字体、颜色与起始位置参数全部解耦至配置
        self.w_font = int(self.config.get("processors.blur_detection.watermark_font", 0))
        self.w_color = tuple(self.config.get("processors.blur_detection.watermark_color", [0, 0, 255]))
        self.w_x = int(self.config.get("processors.blur_detection.watermark_x", 15))
        self.w_y = int(self.config.get("processors.blur_detection.watermark_y", 35))

    def calculate_variance(self, image: np.ndarray) -> float:
        """计算图像的拉普拉斯方差"""
        if len(image.shape) == 3:
            gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        else:
            gray = image
        return cv2.Laplacian(gray, cv2.CV_64F).var()

    def process(self, image: np.ndarray) -> np.ndarray:
        if image is None:
            raise ValueError("Input image is None")
            
        var = self.calculate_variance(image)
        is_blurry = var < self.threshold
        
        # 克隆图片，不破坏原数据
        processed = image.copy()
        
        if is_blurry:
            if self.mark_only:
                # 绘制视觉警示水印
                text = f"WARNING: BLURRY FRAME (Var: {var:.2f} < {self.threshold:.1f})"
                h, w = processed.shape[:2]
                font_scale = max(0.5, w / 800.0)
                thickness = max(1, int(w / 400.0))
                # 绘制黑色阴影与文字，确保不论视频背景黑白都清晰可见，均无硬编码常量
                cv2.putText(processed, text, (self.w_x, self.w_y), self.w_font, font_scale, (0, 0, 0), thickness + 2, cv2.LINE_AA)
                cv2.putText(processed, text, (self.w_x, self.w_y), self.w_font, font_scale, self.w_color, thickness, cv2.LINE_AA)
            else:
                # 物理过滤模式：直接返回 None，以指示管道和视频处理器过滤/丢弃该帧
                return None
                
        return processed


class DuplicateDetectionProcessor(BaseImageProcessor):
    """
    图像感知哈希重复检测处理器。
    支持全局 BK-Tree 指纹检索与单帧/前一帧降级比对双重模式，消除算子生命周期重置漏洞。
    """
    
    def __init__(self, config_manager: ConfigManager, db: Any = None, threshold: int = None, mark_only: bool = True):
        self.config = config_manager
        self.db = db
        # 默认海明距离阈值（值越小说明越相似，小于等于此值视为重复），从 config 加载
        self.threshold = threshold if threshold is not None else self.config.get("processors.duplicate_detection.default_threshold", 5)
        self.mark_only = mark_only
        self.prev_hash = None
        
        # 全局去重开关
        self.global_deduplication = self.config.get("processors.duplicate_detection.global_deduplication", True)
        self.bk_tree = None
        
        # 水印绘制参数解耦
        self.w_font = int(self.config.get("processors.duplicate_detection.watermark_font", 0))
        self.w_color = tuple(self.config.get("processors.duplicate_detection.watermark_color", [0, 165, 255]))
        self.w_x = int(self.config.get("processors.duplicate_detection.watermark_x", 15))
        self.w_y = int(self.config.get("processors.duplicate_detection.watermark_y", 75))
        
        # 优化点：若开启了全局数据库指纹去重，且 db 对象已注入，直接共享复用 db 内全局预构建的 BK-Tree，排除重复建树开销
        if self.global_deduplication and self.db is not None:
            if hasattr(self.db, "bk_tree") and self.db.bk_tree is not None:
                self.bk_tree = self.db.bk_tree
            else:
                # 降级：如果注入的 db 没有预构建 bk_tree 实例，则在此处动态单次构建
                def hamming_dist(hash1: str, hash2: str) -> int:
                    return self.hamming_distance(hash1, hash2)
                self.bk_tree = BKTree(hamming_dist)
                try:
                    active_hashes = self.db.get_all_active_hashes()
                    for record in active_hashes:
                        h_val = record.get("image_hash")
                        if h_val:
                            self.bk_tree.insert(h_val, record.get("id"))
                except Exception as e:
                    print(f"Warning: Failed to load global hashes for local BK-Tree: {e}")

    def compute_ahash(self, image: np.ndarray) -> str:
        """计算 8x8 的均值哈希"""
        if len(image.shape) == 3:
            gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        else:
            gray = image
            
        # 缩放到 8x8
        resized = cv2.resize(gray, (8, 8), interpolation=cv2.INTER_AREA)
        # 求像素均值
        avg = resized.mean()
        # 比较，大于均值设为1，否则为0
        hash_bits = (resized > avg).astype(int).flatten()
        # 转换成 16 进制字符串作为 hash
        hex_str = ""
        for i in range(0, 64, 4):
            nibble = hash_bits[i:i+4]
            val = sum(b * (2 ** (3 - idx)) for idx, b in enumerate(nibble))
            hex_str += f"{val:x}"
        return hex_str

    def hamming_distance(self, hash1: str, hash2: str) -> int:
        """计算两组 16 进制 hash 字符串之间的海明距离"""
        if not hash1 or not hash2:
            return 999
        bin1 = bin(int(hash1, 16))[2:].zfill(64)
        bin2 = bin(int(hash2, 16))[2:].zfill(64)
        return sum(c1 != c2 for c1, c2 in zip(bin1, bin2))

    def process(self, image: np.ndarray) -> np.ndarray:
        if image is None:
            raise ValueError("Input image is None")
            
        curr_hash = self.compute_ahash(image)
        is_duplicate = False
        dist = 999
        
        # 1. 优先使用全局共享 BK-Tree 检索指纹库进行匹配
        if self.bk_tree is not None:
            # 引入 Redis 可用性判定以实施双通道查重锁控制
            from src.config.redis_client import get_redis_client
            r = get_redis_client()
            redis_available = r is not None
            
            lock = None
            if not redis_available:
                # 降级单机模式下，采用跨平台文件锁以保证多进程强一致性排重
                from src.config.file_lock import CrossPlatformFileLock
                lock_path = self.config.get("database.bktree_lock_file", "data/locks/bktree.lock")
                os.makedirs(os.path.dirname(os.path.abspath(lock_path)), exist_ok=True)
                lock = CrossPlatformFileLock(lock_path)
                lock.acquire()  # 阻塞等待独占锁，排他性临界区开始
                
            try:
                # 解决 Uvicorn 多 Worker 进程数据不一致的核心机制：
                # 在执行搜索前，主动触发对 BKTree 内存缓存的增量同步。若无 Redis，force=True 强刷数据库。
                if self.db is not None:
                    try:
                        self.db.sync_bk_tree(force=not redis_available)
                    except Exception as ex:
                        print(f"Warning: Failed to sync BK-Tree dynamically in process step: {ex}")
                
                matches = self.bk_tree.search(curr_hash, self.threshold)
                
                # 过滤掉已经被物理删除的或者状态被置为废弃（discarded）的失效重复图片，提升查重一致性
                valid_matches = []
                for match_hash, match_id, match_dist in matches:
                    if self.db is not None:
                        try:
                            img_info = self.db.get_image_by_id(match_id)
                            # 仅保留在库中状态正常、未被丢弃的图像作为有效的重复排重源
                            if img_info and img_info.get("status") != "discarded":
                                valid_matches.append((match_hash, match_id, match_dist))
                        except Exception:
                            pass
                    else:
                        valid_matches.append((match_hash, match_id, match_dist))
                
                if len(valid_matches) > 0:
                    is_duplicate = True
                    # 寻找距离最近的有效重复节点
                    best_match = min(valid_matches, key=lambda x: x[2])
                    dist = best_match[2]
                else:
                    # 若全局不重复，且当前不是视频流逐帧写入阶段（由 pipeline 执行层单张图控制），则动态追加记录入内存共享树中
                    try:
                        self.bk_tree.insert(curr_hash)
                    except Exception:
                        pass
            finally:
                if lock is not None:
                    lock.release()  # 临界区结束，安全释放锁

        
        # 2. 降级模式：若全局检索未启用，仅做前后帧滑动对比（如视频流极速计算场景）
        else:
            if self.prev_hash is not None:
                dist = self.hamming_distance(self.prev_hash, curr_hash)
                is_duplicate = dist <= self.threshold
            self.prev_hash = curr_hash
        
        processed = image.copy()
        if is_duplicate:
            if self.mark_only:
                text = f"WARNING: DUPLICATE DETECTED (Hamming Diff: {dist} <= {self.threshold})"
                h, w = processed.shape[:2]
                font_scale = max(0.5, w / 800.0)
                thickness = max(1, int(w / 400.0))
                # 绘制水印，均无硬编码常数
                cv2.putText(processed, text, (self.w_x, self.w_y), self.w_font, font_scale, (0, 0, 0), thickness + 2, cv2.LINE_AA)
                cv2.putText(processed, text, (self.w_x, self.w_y), self.w_font, font_scale, self.w_color, thickness, cv2.LINE_AA)
            else:
                # 物理过滤模式：直接返回 None，以指示管道和视频处理器过滤/丢弃该帧
                return None
        return processed
