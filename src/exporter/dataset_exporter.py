import os
from typing import Dict, Type
from src.config.config_manager import ConfigManager
from src.db.db_manager import DBManager
from src.exporter.base_exporter import BaseDatasetExporter
from src.exporter.yolo_exporter import YoloDatasetExporter
from src.exporter.coco_exporter import CocoDatasetExporter
from src.exporter.voc_exporter import VocDatasetExporter
from src.exporter.kitti_exporter import KittiDatasetExporter
from src.exporter.nuscenes_exporter import NuscenesDatasetExporter
from src.exporter.imagenet_exporter import ImagenetDatasetExporter

class DatasetExporter:
    """
    数据集导出引擎上下文/管理器。
    支持策略插件模式，根据 format 参数调度不同格式 of Exporter 实现。
    符合单一职责与开闭原则。
    """

    def __init__(self, config_manager: ConfigManager, db_manager: DBManager):
        self.config = config_manager
        self.db = db_manager

        # 策略注册表，便于未来平滑扩展 KITTI, TFRecord, MindRecord 等其它格式
        self._exporters: Dict[str, Type[BaseDatasetExporter]] = {
            "yolo": YoloDatasetExporter,
            "coco": CocoDatasetExporter,
            "voc": VocDatasetExporter,
            "kitti": KittiDatasetExporter,
            "nuscenes": NuscenesDatasetExporter,
            "imagenet": ImagenetDatasetExporter
        }

    def export_dataset(self, format_type: str) -> str:
        """
        统一数据集导出方法。
        根据指定格式实例化对应的策略导出类执行打包。
        """
        fmt = format_type.lower()
        if fmt not in self._exporters:
            raise ValueError(
                f"Unsupported export dataset format: {format_type}. "
                f"Supported formats are: {list(self._exporters.keys())}"
            )

        exporter_cls = self._exporters[fmt]
        exporter = exporter_cls(self.config, self.db)
        return exporter.export()

    def export_coco(self) -> str:
        """COCO 导出，兼容历史接口"""
        return self.export_dataset("coco")

    def export_yolo(self) -> str:
        """YOLO 导出，兼容历史接口"""
        return self.export_dataset("yolo")

    def export_voc(self) -> str:
        """Pascal VOC XML 导出，兼容历史接口"""
        return self.export_dataset("voc")

    def export_kitti(self) -> str:
        """KITTI 3D 联合标定数据集导出"""
        return self.export_dataset("kitti")

    def export_nuscenes(self) -> str:
        """nuScenes 3D/2D 跨模态联合标注数据集导出"""
        return self.export_dataset("nuscenes")

    def export_imagenet(self) -> str:
        """ImageNet classification dataset export."""
        return self.export_dataset("imagenet")
