from abc import ABC, abstractmethod
from typing import List, Dict, Any

class BaseModelAdapter(ABC):
    """
    模型推理适配器基类（策略模式接口）。
    用于屏蔽API、ONNX、PyTorch等各种底层模型的差异，提供统一的分类与目标检测接口。
    """
    
    @property
    def inference_lock(self):
        if not hasattr(self, '_inference_lock_internal'):
            import threading
            self._inference_lock_internal = threading.Lock()
        return self._inference_lock_internal
    
    @abstractmethod
    def predict_classification(self, image_path: str) -> Dict[str, Any]:
        """
        图像分类预标注。
        
        Args:
            image_path (str): 图像文件的本地绝对路径。
            
        Returns:
            Dict[str, Any]: 格式如: {"label": "cat", "confidence": 0.95}
        """
        pass
        
    @abstractmethod
    def predict_detection(self, image_path: str) -> List[Dict[str, Any]]:
        """
        目标检测预标注（画框）。
        
        Args:
            image_path (str): 图像文件的本地绝对路径。
            
        Returns:
            List[Dict[str, Any]]: 检测到的目标框列表，格式如下:
            [
                {
                    "label": "dog",
                    "confidence": 0.89,
                    # 归一化坐标: [ymin, xmin, ymax, xmax]，取值在 0.0 ~ 1.0 之间
                    "box": [0.1, 0.2, 0.5, 0.6] 
                }
            ]
        """
        pass
