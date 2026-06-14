import os
import cv2
import uuid
from abc import ABC, abstractmethod
from typing import List, Dict, Any
from src.config.config_manager import ConfigManager
from src.db.db_manager import DBManager

class BaseDatasetExporter(ABC):
    """
    数据集导出插件策略基类。
    """
    
    def __init__(self, config_manager: ConfigManager, db_manager: DBManager):
        self.config = config_manager
        self.db = db_manager
        self.export_dir = self.config.get("storage.export_dir", "data/exports")
        os.makedirs(self.export_dir, exist_ok=True)

    def _new_export_zip_path(self, format_name: str) -> str:
        return os.path.join(self.export_dir, f"{format_name}_dataset_{uuid.uuid4().hex}.zip")

    def _make_temp_export_dir(self, format_name: str) -> str:
        temp_root = os.path.abspath(
            self.config.get("storage.export_temp_dir") or os.path.join(self.export_dir, "_tmp")
        )
        os.makedirs(temp_root, exist_ok=True)
        temp_dir = os.path.join(temp_root, f"{format_name}_{uuid.uuid4().hex}")
        os.makedirs(temp_dir, exist_ok=False)
        return temp_dir

    @abstractmethod
    def export(self) -> str:
        """
        核心导出接口，由子类实现具体数据集打包逻辑。
        返回打包后的 ZIP 压缩包物理路径。
        """
        pass

    def _is_polygon_self_intersecting(self, pts: List[List[float]]) -> bool:
        """后端自相交几何检测与校验"""
        def ccw(A, B, C):
            return (C[1] - A[1]) * (B[0] - A[0]) > (B[1] - A[1]) * (C[0] - A[0])

        def intersect(A, B, C, D):
            if (A[0] == C[0] and A[1] == C[1]) or (A[0] == D[0] and A[1] == D[1]) or \
               (B[0] == C[0] and B[1] == C[1]) or (B[0] == D[0] and B[1] == D[1]):
                return False
            return ccw(A, C, D) != ccw(B, C, D) and ccw(A, B, C) != ccw(A, B, D)

        n = len(pts)
        if n < 4:
            return False

        edges = []
        for i in range(n):
            edges.append((pts[i], pts[(i + 1) % n]))

        for i in range(len(edges)):
            for j in range(i + 1, len(edges)):
                if intersect(edges[i][0], edges[i][1], edges[j][0], edges[j][1]):
                    return True
        return False

    def _get_image_size(self, image_path: str) -> tuple:
        """获取物理图片的实际宽高尺寸"""
        try:
            img = cv2.imread(image_path)
            if img is not None:
                h, w = img.shape[:2]
                return w, h
        except Exception as e:
            print(f"Failed to read image dimensions: {e}")
        return 640, 480
