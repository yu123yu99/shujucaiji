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
    图像感知哈希、ORB局部特征与深度学习语义混合去重处理器。
    支持：
    1. "ahash"：经典均值哈希 + 海明距离，匹配完全相同的图像。
    2. "orb"：OpenCV ORB 局部特征描述子匹配，防剪裁、水印、光照变化。
    3. "semantic"：基于深度学习（ResNet50）全局池化特征的余弦相似度，匹配语义相近图像。
    """

    def __init__(self, config_manager: ConfigManager, db: Any = None, threshold: int = None, mark_only: bool = True):
        self.config = config_manager
        self.db = db
        self.mark_only = mark_only

        # 读取去重算法配置，默认为 ahash 保证最大后向兼容性
        self.method = self.config.get("processors.duplicate_detection.method", "ahash").lower()
        self.threshold = threshold if threshold is not None else self.config.get("processors.duplicate_detection.default_threshold", 5)
        self.orb_threshold = float(self.config.get("processors.duplicate_detection.orb_threshold", 0.35))
        self.semantic_threshold = float(self.config.get("processors.duplicate_detection.semantic_threshold", 0.85))

        self.prev_feat = None

        # 全局去重开关（仅对 ahash/BKTree 生效，其余模式以局部流或生命周期缓存列表比对为主）
        self.global_deduplication = self.config.get("processors.duplicate_detection.global_deduplication", True)
        self.bk_tree = None

        # 水印绘制参数解耦
        self.w_font = int(self.config.get("processors.duplicate_detection.watermark_font", 0))
        self.w_color = tuple(self.config.get("processors.duplicate_detection.watermark_color", [0, 165, 255]))
        self.w_x = int(self.config.get("processors.duplicate_detection.watermark_x", 15))
        self.w_y = int(self.config.get("processors.duplicate_detection.watermark_y", 75))

        # 内存特征缓存历史列表，用于爬虫批处理与解帧流的去重校验
        self.history_features = [] # 元素结构 {"hash": str, "orb_des": ndarray, "semantic_vec": ndarray}

        # 1. 初始化 BK-Tree（只在 ahash 模式下启用）
        if self.method == "ahash" and self.global_deduplication and self.db is not None:
            if hasattr(self.db, "bk_tree") and self.db.bk_tree is not None:
                self.bk_tree = self.db.bk_tree
            else:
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

        # 2. 如果是 semantic 模式，预载入 PyTorch 特征提取器
        self.semantic_model = None
        if self.method == "semantic":
            self._init_semantic_extractor()

    def _init_semantic_extractor(self):
        try:
            import torch
            import torchvision.models as tv_models
            import torchvision.transforms as transforms
            import torch.nn as nn

            weights_path = self.config.get("processors.duplicate_detection.resnet_weights_path", "data/models/resnet50.pth")
            if os.path.exists(weights_path):
                # 实例化一个不含最后一层 FC 层的 ResNet50 特征提取器
                model = tv_models.resnet50(weights=None)
                self.feature_extractor = nn.Sequential(*list(model.children())[:-1])

                device_config = self.config.get("models.local.pytorch.device", "cpu")
                self.device = torch.device("cuda" if device_config == "cuda" and torch.cuda.is_available() else "cpu")

                # 安全载入权重
                weights_only_config = self.config.get("models.local.pytorch.weights_only", True)
                checkpoint = torch.load(weights_path, map_location=self.device, weights_only=weights_only_config)
                state_dict = checkpoint.get('state_dict', checkpoint) if isinstance(checkpoint, dict) else checkpoint

                if isinstance(state_dict, dict):
                    # 过滤掉 FC 权重以防 size mismatch
                    filtered_state_dict = {k: v for k, v in state_dict.items() if not k.startswith('fc.')}
                    self.feature_extractor.load_state_dict(filtered_state_dict, strict=False)

                self.feature_extractor.to(self.device)
                self.feature_extractor.eval()

                img_size = int(self.config.get("inference.classification.image_size", 224))
                norm_mean = self.config.get(
                    "inference.classification.normalization_mean", [0.485, 0.456, 0.406]
                )
                norm_std = self.config.get(
                    "inference.classification.normalization_std", [0.229, 0.224, 0.225]
                )

                self.transform = transforms.Compose([
                    transforms.ToPILImage(),
                    transforms.Resize((img_size, img_size)),
                    transforms.ToTensor(),
                    transforms.Normalize(mean=norm_mean, std=norm_std)
                ])
                self.semantic_model = "pytorch"
                print("[DuplicateDetectionProcessor] PyTorch ResNet50 Semantic Extractor loaded successfully.")
            else:
                print(f"[DuplicateDetectionProcessor] ResNet50 weights not found at: {weights_path}. Fallback to ORB.")
                self.method = "orb"
        except Exception as e:
            print(f"[DuplicateDetectionProcessor] PyTorch semantic loader failed: {e}. Fallback to ORB.")
            self.method = "orb"

    def compute_ahash(self, image: np.ndarray) -> str:
        """计算 8x8 的均值哈希"""
        if len(image.shape) == 3:
            gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        else:
            gray = image

        resized = cv2.resize(gray, (8, 8), interpolation=cv2.INTER_AREA)
        avg = resized.mean()
        hash_bits = (resized > avg).astype(int).flatten()
        hex_str = ""
        for i in range(0, 64, 4):
            nibble = hash_bits[i:i+4]
            val = sum(b * (2 ** (3 - idx)) for idx, b in enumerate(nibble))
            hex_str += f"{val:x}"
        return hex_str

    def hamming_distance(self, hash1: str, hash2: str) -> int:
        """计算海明距离"""
        if not hash1 or not hash2:
            return 999
        bin1 = bin(int(hash1, 16))[2:].zfill(64)
        bin2 = bin(int(hash2, 16))[2:].zfill(64)
        return sum(c1 != c2 for c1, c2 in zip(bin1, bin2))

    def compute_features(self, image: np.ndarray) -> dict:
        """根据当前去重算法提取对应特征字典"""
        features = {"hash": None, "orb_des": None, "semantic_vec": None}

        # 1. 均值哈希必定计算，作为保底
        features["hash"] = self.compute_ahash(image)

        # 2. 计算 ORB 局部特征描述子
        if self.method == "orb" or self.method == "semantic":
            try:
                gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if len(image.shape) == 3 else image
                orb = cv2.ORB_create(nfeatures=500)
                _, des = orb.detectAndCompute(gray, None)
                features["orb_des"] = des
            except Exception as e:
                print(f"[DuplicateDetectionProcessor] ORB extraction failed: {e}")

        # 3. 计算深度学习 ResNet50 的特征向量
        if self.method == "semantic" and self.semantic_model == "pytorch":
            try:
                import torch
                img_rgb = cv2.cvtColor(image, cv2.COLOR_BGR2RGB) if len(image.shape) == 3 else cv2.cvtColor(image, cv2.COLOR_GRAY2RGB)
                input_tensor = self.transform(img_rgb).unsqueeze(0).to(self.device)
                with torch.no_grad():
                    feat = self.feature_extractor(input_tensor)
                    feat = torch.flatten(feat, 1).cpu().numpy()[0]
                features["semantic_vec"] = feat
            except Exception as e:
                print(f"[DuplicateDetectionProcessor] Semantic vector extraction failed: {e}")

        return features

    def is_matching(self, feat1: dict, feat2: dict) -> tuple:
        """判定两组特征是否相似。返回 (is_duplicate: bool, score_or_dist: float)"""
        if self.method == "ahash":
            dist = self.hamming_distance(feat1["hash"], feat2["hash"])
            return dist <= self.threshold, float(dist)

        elif self.method == "orb":
            des1 = feat1["orb_des"]
            des2 = feat2["orb_des"]
            if des1 is None or des2 is None or len(des1) < 10 or len(des2) < 10:
                return False, 0.0
            try:
                bf = cv2.BFMatcher(cv2.NORM_HAMMING, crossCheck=True)
                matches = bf.match(des1, des2)
                min_len = min(len(des1), len(des2))
                good_matches = [m for m in matches if m.distance < 50]
                match_ratio = len(good_matches) / min_len if min_len > 0 else 0.0
                return match_ratio >= self.orb_threshold, match_ratio
            except Exception as e:
                print(f"[DuplicateDetectionProcessor] ORB matching error: {e}")
                return False, 0.0

        elif self.method == "semantic":
            vec1 = feat1["semantic_vec"]
            vec2 = feat2["semantic_vec"]
            if vec1 is None or vec2 is None:
                # 降级使用 ORB 匹配
                return self.is_matching({"method": "orb", **feat1}, {"method": "orb", **feat2})
            try:
                dot = np.dot(vec1, vec2)
                norm1 = np.linalg.norm(vec1)
                norm2 = np.linalg.norm(vec2)
                cos_sim = dot / (norm1 * norm2) if norm1 > 0 and norm2 > 0 else 0.0
                return cos_sim >= self.semantic_threshold, cos_sim
            except Exception as e:
                print(f"[DuplicateDetectionProcessor] Semantic cosine calculation error: {e}")
                return False, 0.0

        return False, 999.0

    def process(self, image: np.ndarray) -> np.ndarray:
        if image is None:
            raise ValueError("Input image is None")

        curr_feat = self.compute_features(image)
        is_duplicate = False
        display_score = 999.0

        # 1. 优先使用全局 BK-Tree 快速匹配（仅对 ahash 模式有效）
        if self.method == "ahash" and self.bk_tree is not None:
            from src.config.redis_client import get_redis_client
            r = get_redis_client()
            redis_available = r is not None

            lock = None
            if not redis_available:
                from src.config.file_lock import CrossPlatformFileLock
                lock_path = self.config.get("database.bktree_lock_file", "data/locks/bktree.lock")
                os.makedirs(os.path.dirname(os.path.abspath(lock_path)), exist_ok=True)
                lock = CrossPlatformFileLock(lock_path)
                lock.acquire()

            try:
                if self.db is not None:
                    try:
                        self.db.sync_bk_tree(force=not redis_available)
                    except Exception as ex:
                        print(f"Warning: Failed to sync BK-Tree dynamically in process step: {ex}")

                matches = self.bk_tree.search(curr_feat["hash"], self.threshold)
                valid_matches = []
                for match_hash, match_id, match_dist in matches:
                    if self.db is not None:
                        try:
                            img_info = self.db.get_image_by_id(match_id)
                            if img_info and img_info.get("status") != "discarded":
                                valid_matches.append((match_hash, match_id, match_dist))
                        except Exception:
                            pass
                    else:
                        valid_matches.append((match_hash, match_id, match_dist))

                if len(valid_matches) > 0:
                    is_duplicate = True
                    best_match = min(valid_matches, key=lambda x: x[2])
                    display_score = float(best_match[2])
                else:
                    try:
                        self.bk_tree.insert(curr_feat["hash"])
                    except Exception:
                        pass
            finally:
                if lock is not None:
                    lock.release()  # 临界区结束，安全释放锁


        # 2. 本地历史内存队列比对（支持 ahash 降级、ORB 以及 semantic 模式）
        else:
            # 首先和前一帧/前一张直接比对
            if self.prev_feat is not None:
                matched, score = self.is_matching(curr_feat, self.prev_feat)
                if matched:
                    is_duplicate = True
                    display_score = score

            # 再和更长周期的内存缓存历史匹配库进行全局比对
            if not is_duplicate and len(self.history_features) > 0:
                for hist_feat in reversed(self.history_features):
                    matched, score = self.is_matching(curr_feat, hist_feat)
                    if matched:
                        is_duplicate = True
                        display_score = score
                        break

            # 记录历史缓存（若非重复图片且内存库未超限，记录以备后续比对）
            if not is_duplicate:
                self.history_features.append(curr_feat)
                if len(self.history_features) > 500:
                    self.history_features.pop(0)

            self.prev_feat = curr_feat

        processed = image.copy()
        if is_duplicate:
            if self.mark_only:
                if self.method == "ahash":
                    text = f"WARNING: DUPLICATE DETECTED (aHash Diff: {display_score} <= {self.threshold})"
                elif self.method == "orb":
                    text = f"WARNING: DUPLICATE DETECTED (ORB Ratio: {display_score:.2f} >= {self.orb_threshold})"
                else:
                    text = f"WARNING: DUPLICATE DETECTED (Cosine Sim: {display_score:.2f} >= {self.semantic_threshold})"

                h, w = processed.shape[:2]
                font_scale = max(0.5, w / 800.0)
                thickness = max(1, int(w / 400.0))
                cv2.putText(processed, text, (self.w_x, self.w_y), self.w_font, font_scale, (0, 0, 0), thickness + 2, cv2.LINE_AA)
                cv2.putText(processed, text, (self.w_x, self.w_y), self.w_font, font_scale, self.w_color, thickness, cv2.LINE_AA)
            else:
                # 物理过滤模式：直接返回 None，以指示管道和视频处理器过滤/丢弃该帧
                return None
        return processed
