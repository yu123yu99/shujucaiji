import numpy as np
from typing import List, Dict, Any
from src.config.config_manager import ConfigManager
from src.processor.base_processor import BaseImageProcessor
from src.processor.filters import MeanFilterProcessor, MedianFilterProcessor, GaussianBlurProcessor, ResizeProcessor
from src.processor.binarization import BinarizationProcessor
from src.processor.edges import CannyEdgeProcessor
from src.processor.histogram import HistogramEqualizationProcessor
from src.processor.dehaze import DehazingProcessor
from src.processor.segmentation import GrabCutProcessor
from src.processor.polygon_segmentation import PolygonSegmentationProcessor
from src.processor.data_cleaner import BlurDetectionProcessor, DuplicateDetectionProcessor
from src.processor.histogram_matching import HistogramMatchingProcessor
from src.processor.super_resolution import SuperResolutionProcessor
from src.processor.perspective import PerspectiveTransformProcessor
from src.processor.hough_circles import HoughCirclesProcessor
from src.processor.ocr_enhance import TextOcrEnhanceProcessor
from src.processor.reflection_removal import ReflectionRemovalProcessor

class ImageProcessingPipeline:
    """
    图像处理流水线管道。
    负责组合并顺序执行多个图像处理器。
    符合组合模式与单一职责原则。
    """
    def __init__(self, config_manager: ConfigManager):
        self.config = config_manager
        self.processors: List[BaseImageProcessor] = []

    def add_processor(self, processor: BaseImageProcessor) -> 'ImageProcessingPipeline':
        """手动添加处理器，支持链式调用"""
        self.processors.append(processor)
        return self

    def execute(self, image: np.ndarray) -> np.ndarray:
        """顺序执行所有处理器"""
        if image is None:
            raise ValueError("Input image to pipeline is None")
            
        processed_image = image.copy()
        for processor in self.processors:
            processed_image = processor.process(processed_image)
            if processed_image is None:
                return None
            
        return processed_image

    @classmethod
    def from_config_list(cls, config_manager: ConfigManager, pipeline_configs: List[Dict[str, Any]], db: Any = None) -> 'ImageProcessingPipeline':
        """
        从配置列表动态构建流水线并支持底层数据库依赖注入。
        配置示例:
        [
            {"type": "mean_filter", "params": {"kernel_size": 5}},
            {"type": "binarization", "params": {"threshold": 120, "binarization_type": "THRESH_BINARY"}}
        ]
        """
        import inspect
        pipeline = cls(config_manager)
        
        # 处理器类型映射表，实现工厂逻辑，方便随时按需增加新算子
        processor_factory = {
            "mean_filter": MeanFilterProcessor,
            "median_filter": MedianFilterProcessor,
            "gaussian_blur": GaussianBlurProcessor,
            "binarization": BinarizationProcessor,
            "canny_edge": CannyEdgeProcessor,
            "histogram_equalization": HistogramEqualizationProcessor,
            "resize": ResizeProcessor,
            "dehazing": DehazingProcessor,
            "grabcut": GrabCutProcessor,
            "polygon_segmentation": PolygonSegmentationProcessor,
            "blur_detection": BlurDetectionProcessor,
            "duplicate_detection": DuplicateDetectionProcessor,
            "histogram_matching": HistogramMatchingProcessor,
            "super_resolution": SuperResolutionProcessor,
            "perspective_transform": PerspectiveTransformProcessor,
            "hough_circles": HoughCirclesProcessor,
            "ocr_enhance": TextOcrEnhanceProcessor,
            "reflection_removal": ReflectionRemovalProcessor
        }
        
        for config in pipeline_configs:
            proc_type = config.get("type")
            params = config.get("params", {})
            
            if proc_type not in processor_factory:
                raise ValueError(f"Unknown processor type: {proc_type}")
                
            # 实例化处理器，利用反射检查是否支持注入数据库对象 db
            processor_cls = processor_factory[proc_type]
            sig = inspect.signature(processor_cls)
            if "db" in sig.parameters:
                processor_instance = processor_cls(config_manager, db=db, **params)
            else:
                processor_instance = processor_cls(config_manager, **params)
            pipeline.add_processor(processor_instance)
            
        return pipeline
