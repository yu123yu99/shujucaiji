import os
import uuid
import cv2
import hashlib
import logging
from typing import List, Dict, Any
from sqlalchemy import func

from src.config.config_manager import ConfigManager
from src.db.db_manager import DBManager
from src.processor.pipeline import ImageProcessingPipeline

logger = logging.getLogger(__name__)

class ImageService:
    """
    SOLID 架构解耦：图像业务逻辑服务层 (Service Layer)。
    将原路由层中的图像预处理、瓦片金字塔裁剪、缓存指纹生成等逻辑沉淀在此，满足单一职责。
    """
    def __init__(self, config: ConfigManager, db: DBManager):
        self.config = config
        self.db = db

    def generate_images_etag(self, include_missing: bool = False) -> str:
        """
        根据当前数据库图片和标注数量、最后修改等总盘信息，极速生成全局缓存协商 ETag 指纹
        """
        session = self.db.Session()
        try:
            from src.db.models import ImageModel, AnnotationModel
            max_img_id = session.query(func.max(ImageModel.id)).scalar() or 0
            img_count = session.query(func.count(ImageModel.id)).scalar() or 0
            ann_count = session.query(func.count(AnnotationModel.id)).scalar() or 0
            locked_count = session.query(func.count(ImageModel.id)).filter(ImageModel.locked_by.isnot(None)).scalar() or 0
            image_paths = session.query(ImageModel.local_path).all()
            available_count = sum(
                1
                for (local_path,) in image_paths
                if local_path and os.path.exists(local_path)
            )

            fingerprint = f"{max_img_id}_{img_count}_{available_count}_{ann_count}_{locked_count}_{include_missing}"
            return f'W/"{hashlib.md5(fingerprint.encode()).hexdigest()}"'
        except Exception as e:
            logger.exception("Failed to generate fast ETag fingerprint: %s", e)
            raise e
        finally:
            self.db.Session.remove()

    def process_image(self, image_id: int, pipeline_configs: List[Dict[str, Any]]) -> Dict[str, Any]:
        """
        核心图像预处理服务：
        加载图片、执行算子流水线、自动更新指纹、注册资产
        """
        image_info = self.db.get_image_by_id(image_id)
        if not image_info:
            raise ValueError("Image not found")

        local_path = image_info["local_path"]
        img = cv2.imread(local_path)
        if img is None:
            raise ValueError("Failed to read image file.")

        # 构建并执行算子管道
        pipeline = ImageProcessingPipeline.from_config_list(self.config, pipeline_configs, db=self.db)
        processed_img = pipeline.execute(img)

        # 物理过滤
        if processed_img is None:
            self.db.update_image_status(image_id, "discarded")
            return {
                "status": "filtered",
                "message": "Image was filtered and moved to trash.",
                "processed_image_path": None,
                "processed_image_id": None,
                "processed_filename": None,
            }

        # 保存处理后资产
        processed_dir = self.config.get("storage.processed_data_dir", "data/processed")
        os.makedirs(processed_dir, exist_ok=True)

        source_name = os.path.basename(image_info["filename"])
        name, ext = os.path.splitext(source_name)
        suffix = uuid.uuid4().hex[:8]
        processed_filename = f"proc_{image_id}_{name}_{suffix}{ext or '.png'}"
        processed_path = os.path.join(processed_dir, processed_filename)
        cv2.imwrite(processed_path, processed_img)

        processed_image_id = self.db.add_image(processed_filename, processed_path)

        # 特征哈希计算并更新 (防重复资产)
        try:
            from src.processor.data_cleaner import DuplicateDetectionProcessor
            cleaner = DuplicateDetectionProcessor(self.config)
            h_val = cleaner.compute_ahash(processed_img)
            self.db.update_image_hash(image_id, h_val)
            self.db.update_image_hash(processed_image_id, h_val)
        except Exception as ex:
            logger.warning("Error updating image hash fingerprint: %s", ex)

        return {
            "status": "success",
            "processed_image_path": processed_path,
            "processed_image_id": processed_image_id,
            "processed_filename": processed_filename,
        }

    def process_image_dag(self, image_id: int, dag_configs: List[Dict[str, Any]]) -> Dict[str, Any]:
        """
        基于 DAG 的通用预处理拓扑流水线服务：
        加载图片、执行 DAG 拓扑管道、更新指纹、注册资产
        """
        image_info = self.db.get_image_by_id(image_id)
        if not image_info:
            raise ValueError("Image not found")

        local_path = image_info["local_path"]
        img = cv2.imread(local_path)
        if img is None:
            raise ValueError("Failed to read image file.")

        from src.processor.pipeline import DAGImageProcessingPipeline
        pipeline = DAGImageProcessingPipeline.from_dag_config(self.config, dag_configs, db=self.db)
        processed_img = pipeline.execute(img)

        # 物理过滤
        if processed_img is None:
            self.db.update_image_status(image_id, "discarded")
            return {
                "status": "filtered",
                "message": "Image was filtered and moved to trash.",
                "processed_image_path": None,
                "processed_image_id": None,
                "processed_filename": None,
            }

        # 保存处理后资产
        processed_dir = self.config.get("storage.processed_data_dir", "data/processed")
        os.makedirs(processed_dir, exist_ok=True)

        source_name = os.path.basename(image_info["filename"])
        name, ext = os.path.splitext(source_name)
        suffix = uuid.uuid4().hex[:8]
        processed_filename = f"proc_{image_id}_{name}_{suffix}{ext or '.png'}"
        processed_path = os.path.join(processed_dir, processed_filename)
        cv2.imwrite(processed_path, processed_img)
        
        processed_image_id = self.db.add_image(processed_filename, processed_path)

        # 特征哈希计算并更新 (防重复资产)
        try:
            from src.processor.data_cleaner import DuplicateDetectionProcessor
            cleaner = DuplicateDetectionProcessor(self.config)
            h_val = cleaner.compute_ahash(processed_img)
            self.db.update_image_hash(image_id, h_val)
            self.db.update_image_hash(processed_image_id, h_val)
        except Exception as ex:
            logger.warning("Error updating image hash fingerprint: %s", ex)

        return {
            "status": "success",
            "processed_image_path": processed_path,
            "processed_image_id": processed_image_id,
            "processed_filename": processed_filename,
        }


    def process_image_step(self, image_id: int, pipeline_configs: List[Dict[str, Any]], step_index: int) -> Dict[str, Any]:
        """
        单步算子调试预览服务：
        仅执行指定长度的前缀算子管道，便于前端精细化参数调优
        """
        image_info = self.db.get_image_by_id(image_id)
        if not image_info:
            raise ValueError("Image not found")

        local_path = image_info["local_path"]
        img = cv2.imread(local_path)
        if img is None:
            raise ValueError("Failed to read image file.")

        # 截断 pipeline 逻辑，只组装执行前 step_index + 1 个算子
        truncated_configs = pipeline_configs[:step_index + 1]

        # 构建并执行预处理管道
        pipeline = ImageProcessingPipeline.from_config_list(self.config, truncated_configs, db=self.db)
        processed_img = pipeline.execute(img)

        if processed_img is None:
            return {
                "status": "filtered",
                "message": f"Image was filtered at step {step_index}.",
                "processed_image_path": None,
            }

        # 存入临时调试输出目录，返回图像文件路径
        processed_dir = self.config.get("storage.processed_data_dir", "data/processed")
        os.makedirs(processed_dir, exist_ok=True)

        step_filename = f"step_{step_index}_{image_info['filename']}"
        processed_path = os.path.join(processed_dir, step_filename)
        cv2.imwrite(processed_path, processed_img)

        return {"status": "success", "processed_image_path": processed_path}

    def get_image_tile(self, image_id: int, z: int, x: int, y: int) -> bytes:
        """
        高清大图瓦片金字塔惰性剪裁服务，支持高吞吐的 LRU 物理切片缓存
        """
        image_info = self.db.get_image_by_id(image_id)
        if not image_info or not os.path.exists(image_info["local_path"]):
            raise ValueError("Image file not found")

        local_path = image_info["local_path"]
        tile_size = int(self.config.get("processors.tile_pyramid.tile_size", 256))
        max_size = int(self.config.get("processors.tile_cache.max_size", 1000))

        from PIL import Image
        import io
        from src.processor.tile_cache import tile_cache_manager

        cache_key = f"tile_{image_id}_{z}_{x}_{y}"
        cached_data = tile_cache_manager.get(cache_key)
        if cached_data is not None:
            return cached_data

        with Image.open(local_path) as img:
            W, H = img.size

            # 计算当前 Zoom 级别下的绝对像素边界坐标
            scale = 2 ** z
            src_x1 = x * tile_size * scale
            src_y1 = y * tile_size * scale
            src_x2 = (x + 1) * tile_size * scale
            src_y2 = (y + 1) * tile_size * scale

            # 越界过滤：完全无相交返回空透明图
            if src_x1 >= W or src_y1 >= H or src_x2 <= 0 or src_y2 <= 0:
                empty_tile = Image.new("RGBA", (tile_size, tile_size), (0, 0, 0, 0))
                buf = io.BytesIO()
                empty_tile.save(buf, format="PNG")
                tile_bytes = buf.getvalue()
                tile_cache_manager.set(cache_key, tile_bytes, max_size)
                return tile_bytes

            crop_x1 = max(0, src_x1)
            crop_y1 = max(0, src_y1)
            crop_x2 = min(W, src_x2)
            crop_y2 = min(H, src_y2)

            cropped = img.crop((crop_x1, crop_y1, crop_x2, crop_y2))

            target_w = int(round((crop_x2 - crop_x1) / scale))
            target_h = int(round((crop_y2 - crop_y1) / scale))

            if target_w <= 0 or target_h <= 0:
                empty_tile = Image.new("RGBA", (tile_size, tile_size), (0, 0, 0, 0))
                buf = io.BytesIO()
                empty_tile.save(buf, format="PNG")
                tile_bytes = buf.getvalue()
                tile_cache_manager.set(cache_key, tile_bytes, max_size)
                return tile_bytes

            # 重置缩放
            resized = cropped.resize((target_w, target_h), Image.Resampling.BILINEAR)

            pad_x = 0
            if src_x1 < 0:
                pad_x = int(round(abs(src_x1) / scale))
            pad_y = 0
            if src_y1 < 0:
                pad_y = int(round(abs(src_y1) / scale))

            tile_img = Image.new("RGBA", (tile_size, tile_size), (0, 0, 0, 0))
            tile_img.paste(resized, (pad_x, pad_y))

            buf = io.BytesIO()
            tile_img.save(buf, format="PNG")
            tile_bytes = buf.getvalue()
            tile_cache_manager.set(cache_key, tile_bytes, max_size)
            return tile_bytes
