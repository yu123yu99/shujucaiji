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
        """顺序执行所有处理器，带异常隔离与容错机制，支持区域感兴趣 Mask (ROI) 局部控制"""
        if image is None:
            raise ValueError("Input image to pipeline is None")
            
        # 安全前置校验：限制处理的最大像素尺寸，防御超大图使工作线程假死
        max_pixels = int(self.config.get("processors.pipeline.max_safe_pixels", 12000000))
        h, w = image.shape[:2]
        if h * w > max_pixels:
            raise RuntimeError(f"Image resolution ({w}x{h} = {h*w} pixels) exceeds the maximum safe pixels threshold ({max_pixels}). Please scale down the image first to prevent system memory exhaustion.")
            
        import logging
        logger = logging.getLogger("logger_config")
        ignore_errors = bool(self.config.get("processors.pipeline.ignore_errors", False))
            
        processed_image = image.copy()
        for processor in self.processors:
            try:
                # 备份处理前的状态，用以 ROI 局部合成时作为背景层保留
                pre_processed = processed_image.copy()
                
                temp_image = processor.process(processed_image)
                if temp_image is None:
                    raise ValueError(f"Processor {processor.__class__.__name__} returned None")
                
                # 应用 ROI 掩码局部控制（如已配置）
                roi_polygon = getattr(processor, "roi_polygon", None)
                if roi_polygon and len(roi_polygon) >= 3:
                    processed_image = self.apply_roi_mask(pre_processed, temp_image, roi_polygon)
                else:
                    processed_image = temp_image
            except Exception as e:
                proc_name = processor.__class__.__name__
                logger.error(f"Error executing processor '{proc_name}' in pipeline: {str(e)}")
                if not ignore_errors:
                    raise RuntimeError(f"Pipeline failed at processor '{proc_name}': {str(e)}") from e
                # 若 ignore_errors 为 True，保留发生错误前的 processed_image，跳过该算子继续执行后面的
                logger.warning(f"Error ignored. Skipping processor '{proc_name}' and continuing pipeline.")
            
        return processed_image

    def apply_roi_mask(self, original_image: np.ndarray, processed_image: np.ndarray, roi_polygon: list) -> np.ndarray:
        """
        利用 OpenCV 在物理帧层生成 ROI 的二进制多边形掩膜并执行局部合成。
        确保用户定义的 ROI 区域被清洗，背景其余部分像素 100% 保持原始状态。
        """
        import cv2
        h, w = original_image.shape[:2]
        
        # 1. 建立空掩码层
        mask = np.zeros((h, w), dtype=np.uint8)
        
        # 2. 还原归一化多边形坐标为物理图像绝对像素坐标
        pts = np.array([[int(pt[0] * w), int(pt[1] * h)] for pt in roi_polygon], dtype=np.int32)
        cv2.fillPoly(mask, [pts], 255)
        
        # 3. 兼容灰度与彩色通道数互换的场景
        if len(original_image.shape) == 3 and len(processed_image.shape) == 2:
            processed_image = cv2.cvtColor(processed_image, cv2.COLOR_GRAY2BGR)
        elif len(original_image.shape) == 2 and len(processed_image.shape) == 3:
            processed_image = cv2.cvtColor(processed_image, cv2.COLOR_BGR2GRAY)
            
        # 4. 根据掩膜在 CPU 物理层执行高性能拼合
        if len(original_image.shape) == 3:
            mask_3d = np.expand_dims(mask, axis=2)
            out = np.where(mask_3d == 255, processed_image, original_image)
        else:
            out = np.where(mask == 255, processed_image, original_image)
            
        return out

    @classmethod
    def from_config_list(cls, config_manager: ConfigManager, pipeline_configs: List[Dict[str, Any]], db: Any = None) -> 'ImageProcessingPipeline':
        """
        从配置列表动态构建流水线并支持底层数据库依赖注入。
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
            params = config.get("params", {}).copy() # 浅克隆以防污染
            
            # 单独抽出 ROI Polygon 区域掩膜参数以防传入具体类引发 TypeError
            roi_polygon = params.pop("roi_polygon", None)
            
            if proc_type not in processor_factory:
                raise ValueError(f"Unknown processor type: {proc_type}")
                
            # 实例化处理器，利用反射检查是否支持注入数据库对象 db
            processor_cls = processor_factory[proc_type]
            sig = inspect.signature(processor_cls)
            if "db" in sig.parameters:
                processor_instance = processor_cls(config_manager, db=db, **params)
            else:
                processor_instance = processor_cls(config_manager, **params)
                
            # 动态绑定实例 ROI 掩膜控制参数
            processor_instance.roi_polygon = roi_polygon
            
            pipeline.add_processor(processor_instance)
            
        return pipeline


class DAGImageProcessingPipeline:
    """
    基于有向无环图 (DAG) 的多级图像预处理流水线编排引擎。
    支持节点拓扑排序、环路死锁检测以及数据流的自适应传递与多分支 ContextMap 变量引用。
    """
    def __init__(self, config_manager: ConfigManager):
        self.config = config_manager
        self.nodes = {}  # node_id -> {"processor": BaseImageProcessor, "dependencies": list, "params": dict}
        self.sorted_node_ids = []

    def execute(self, image: np.ndarray) -> np.ndarray:
        """
        按照拓扑排序结果依次执行节点。
        """
        if image is None:
            raise ValueError("Input image to pipeline is None")

        # 安全前置校验：限制处理的最大像素尺寸
        max_pixels = int(self.config.get("processors.pipeline.max_safe_pixels", 12000000))
        h, w = image.shape[:2]
        if h * w > max_pixels:
            raise RuntimeError(f"Image resolution ({w}x{h} = {h*w} pixels) exceeds the maximum safe pixels threshold ({max_pixels}).")

        import logging
        logger = logging.getLogger("logger_config")
        ignore_errors = bool(self.config.get("processors.pipeline.ignore_errors", False))

        context_map = {}
        last_output = image

        for node_id in self.sorted_node_ids:
            node_info = self.nodes.get(node_id)
            if not node_info:
                continue

            processor = node_info["processor"]
            deps = node_info["dependencies"]
            params = node_info["params"]

            try:
                # 1. 确定主输入图像
                if not deps:
                    input_image = image
                else:
                    # 默认使用第一个依赖的输出图像
                    dep_id = deps[0]
                    input_image = context_map.get(dep_id)
                    if input_image is None:
                        input_image = image

                # 2. 动态替换以 $ 开头的引用型参数
                resolved_params = {}
                for k, v in params.items():
                    if isinstance(v, str) and v.startswith("$"):
                        ref_id = v[1:]
                        if ref_id in context_map:
                            resolved_params[k] = context_map[ref_id]
                        else:
                            resolved_params[k] = v
                    else:
                        resolved_params[k] = v

                # 3. 将解析出的参数覆盖到处理器实例属性上
                for k, v in resolved_params.items():
                    setattr(processor, k, v)

                # 将整个上下文绑定在处理器实例上，以便特种算子在必要时访问
                setattr(processor, "context", context_map)

                # 备份主输入图像以支持 ROI 局部合成时作为背景层保留
                pre_processed = input_image.copy()

                # 4. 运行处理器
                temp_image = processor.process(input_image)
                if temp_image is None:
                    raise ValueError(f"Processor '{processor.__class__.__name__}' returned None")

                # 5. ROI 掩码局部控制（如已配置）
                roi_polygon = getattr(processor, "roi_polygon", None)
                if roi_polygon and len(roi_polygon) >= 3:
                    output_image = self.apply_roi_mask(pre_processed, temp_image, roi_polygon)
                else:
                    output_image = temp_image

                # 6. 保存节点输出到 context_map
                context_map[node_id] = output_image
                last_output = output_image

            except Exception as e:
                proc_name = processor.__class__.__name__
                logger.error(f"Error executing node '{node_id}' ({proc_name}) in DAG pipeline: {str(e)}")
                if not ignore_errors:
                    raise RuntimeError(f"DAG Pipeline failed at node '{node_id}': {str(e)}") from e
                logger.warning(f"Error ignored. Skipping node '{node_id}' and continuing DAG pipeline.")

        return last_output

    def apply_roi_mask(self, original_image: np.ndarray, processed_image: np.ndarray, roi_polygon: list) -> np.ndarray:
        """
        利用 OpenCV 在物理帧层生成 ROI 的二进制多边形掩膜并执行局部合成。
        """
        import cv2
        h, w = original_image.shape[:2]
        mask = np.zeros((h, w), dtype=np.uint8)
        pts = np.array([[int(pt[0] * w), int(pt[1] * h)] for pt in roi_polygon], dtype=np.int32)
        cv2.fillPoly(mask, [pts], 255)

        if len(original_image.shape) == 3 and len(processed_image.shape) == 2:
            processed_image = cv2.cvtColor(processed_image, cv2.COLOR_GRAY2BGR)
        elif len(original_image.shape) == 2 and len(processed_image.shape) == 3:
            processed_image = cv2.cvtColor(processed_image, cv2.COLOR_BGR2GRAY)

        if len(original_image.shape) == 3:
            mask_3d = np.expand_dims(mask, axis=2)
            out = np.where(mask_3d == 255, processed_image, original_image)
        else:
            out = np.where(mask == 255, processed_image, original_image)

        return out

    @classmethod
    def from_dag_config(cls, config_manager: ConfigManager, dag_configs: List[Dict[str, Any]], db: Any = None) -> 'DAGImageProcessingPipeline':
        """
        从 DAG 配置列表动态构建拓扑流水线。
        """
        import inspect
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

        # 1. 执行拓扑排序和环检测
        sorted_configs = cls.topological_sort_configs(dag_configs)

        pipeline = cls(config_manager)
        pipeline.sorted_node_ids = [node["id"] for node in sorted_configs]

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

        for config in sorted_configs:
            node_id = config["id"]
            proc_type = config.get("type")
            params = config.get("params", {}).copy()
            dependencies = config.get("dependencies", [])

            roi_polygon = params.pop("roi_polygon", None)

            if proc_type not in processor_factory:
                raise ValueError(f"Unknown processor type: {proc_type}")

            processor_cls = processor_factory[proc_type]
            sig = inspect.signature(processor_cls)

            # 在初始化时，如果包含以 $ 开头的参数引用，我们给它注入一个 None 以便顺利过 signature 校验。
            # 执行时我们会将其动态替换成实际的图像对象。
            init_params = {}
            for k, v in params.items():
                if isinstance(v, str) and v.startswith("$"):
                    init_params[k] = None
                else:
                    init_params[k] = v

            if "db" in sig.parameters:
                processor_instance = processor_cls(config_manager, db=db, **init_params)
            else:
                processor_instance = processor_cls(config_manager, **init_params)

            processor_instance.roi_polygon = roi_polygon

            pipeline.nodes[node_id] = {
                "processor": processor_instance,
                "dependencies": dependencies,
                "params": params
            }

        return pipeline

    @staticmethod
    def topological_sort_configs(configs: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """
        Kahn 算法实现拓扑排序，并在检测到环时抛出 ValueError。
        """
        from collections import defaultdict, deque
        adj = defaultdict(list)
        in_degree = {}
        node_by_id = {}

        for node in configs:
            node_id = node["id"]
            in_degree[node_id] = 0
            node_by_id[node_id] = node

        for node in configs:
            node_id = node["id"]
            deps = node.get("dependencies", [])
            for dep in deps:
                if dep in in_degree:
                    adj[dep].append(node_id)
                    in_degree[node_id] += 1

        queue = deque([node_id for node_id, deg in in_degree.items() if deg == 0])
        sorted_configs = []

        while queue:
            u = queue.popleft()
            sorted_configs.append(node_by_id[u])
            for v in adj[u]:
                in_degree[v] -= 1
                if in_degree[v] == 0:
                    queue.append(v)

        if len(sorted_configs) != len(configs):
            raise ValueError("Cycle detected in DAG pipeline")

        return sorted_configs
