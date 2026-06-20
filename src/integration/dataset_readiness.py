import json
import os
from collections import Counter
from typing import Any, Dict, List, Optional


SUPPORTED_FINE_TUNE_TASKS = {"classification", "detection", "segmentation"}


class DatasetReadinessService:
    """Build an auditable preflight report using the trainer's data contract."""

    def __init__(self, config: Any):
        self.config = config

    def evaluate(
        self,
        db: Any,
        task_type: str,
        label_map: Optional[Dict[str, int]] = None,
    ) -> Dict[str, Any]:
        normalized_task = (task_type or "classification").strip().lower()
        normalized_label_map = dict(label_map or {})
        minimum_samples = max(
            1,
            int(self.config.get("training_preparation.minimum_samples", 10)),
        )
        blockers = self._validate_label_map(normalized_label_map)
        warnings: List[str] = []

        if normalized_task not in SUPPORTED_FINE_TUNE_TASKS:
            blockers.append(f"不支持的训练任务类型：{normalized_task}")
            rows: List[Dict[str, Any]] = []
        else:
            rows = list(db.get_labeled_dataset(normalized_task) or [])

        annotation_paths = {
            str(row.get("local_path"))
            for row in rows
            if row.get("local_path")
        }
        distribution = Counter(
            str(row.get("label"))
            for row in rows
            if row.get("label")
        )
        dataset_labels = set(distribution)
        map_labels = set(normalized_label_map)
        unmapped_labels = sorted(dataset_labels - map_labels)
        unused_label_map_entries = sorted(map_labels - dataset_labels)

        missing_file_annotations = 0
        invalid_annotation_count = 0
        usable_classification_rows = 0
        usable_spatial_paths = set()

        for row in rows:
            path = row.get("local_path")
            if not path or not os.path.isfile(path):
                missing_file_annotations += 1
                continue
            if row.get("label") not in normalized_label_map:
                continue

            if normalized_task == "classification":
                usable_classification_rows += 1
                continue

            if self._has_valid_geometry(row, normalized_task):
                usable_spatial_paths.add(os.path.abspath(path))
            else:
                invalid_annotation_count += 1

        usable_samples = (
            usable_classification_rows
            if normalized_task == "classification"
            else len(usable_spatial_paths)
        )

        if not rows:
            blockers.append("当前任务没有已标注数据")
        elif usable_samples == 0:
            blockers.append("没有同时满足文件存在、标签映射和标注格式要求的可用样本")

        if usable_samples < minimum_samples:
            blockers.append(
                f"至少需要 {minimum_samples} 个可用样本，当前仅有 {usable_samples} 个"
            )

        if missing_file_annotations:
            warnings.append(
                f"{missing_file_annotations} 条标注对应的图片文件不存在，将不会进入训练"
            )
        if unmapped_labels:
            warnings.append(
                f"数据集中有 {len(unmapped_labels)} 个标签未配置类别映射"
            )
        if unused_label_map_entries:
            warnings.append(
                f"类别映射中有 {len(unused_label_map_entries)} 个标签尚无已标注样本"
            )
        if invalid_annotation_count:
            warnings.append(
                f"{invalid_annotation_count} 条标注缺少当前任务需要的有效几何数据"
            )

        return {
            "task_type": normalized_task,
            "ready": not blockers,
            "minimum_samples": minimum_samples,
            "annotated_images": len(annotation_paths),
            "annotation_count": len(rows),
            "usable_samples": usable_samples,
            "missing_file_annotations": missing_file_annotations,
            "invalid_annotation_count": invalid_annotation_count,
            "class_count": len(dataset_labels),
            "class_distribution": dict(sorted(distribution.items())),
            "unmapped_labels": unmapped_labels,
            "unused_label_map_entries": unused_label_map_entries,
            "estimated_split": self._estimate_split(usable_samples),
            "blockers": blockers,
            "warnings": warnings,
        }

    @staticmethod
    def _validate_label_map(label_map: Dict[str, int]) -> List[str]:
        blockers: List[str] = []
        if not label_map:
            return ["类别映射不能为空"]

        values = list(label_map.values())
        if any(
            not isinstance(value, int) or isinstance(value, bool) or value < 0
            for value in values
        ):
            blockers.append("类别 ID 必须是非负整数")
        if len(values) != len(set(values)):
            blockers.append("类别 ID 必须唯一")
        return blockers

    @classmethod
    def _has_valid_geometry(cls, row: Dict[str, Any], task_type: str) -> bool:
        box = cls._decode_json(row.get("box"))
        polygon = cls._decode_json(row.get("polygon"))
        if task_type == "segmentation":
            return cls._is_polygon(polygon)
        return cls._is_box(box) or cls._is_polygon(polygon)

    @staticmethod
    def _decode_json(value: Any) -> Any:
        if not isinstance(value, str):
            return value
        try:
            return json.loads(value)
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _is_box(value: Any) -> bool:
        return (
            isinstance(value, (list, tuple))
            and len(value) == 4
            and all(isinstance(item, (int, float)) for item in value)
        )

    @staticmethod
    def _is_polygon(value: Any) -> bool:
        if not isinstance(value, (list, tuple)) or len(value) < 3:
            return False
        return all(
            isinstance(point, (list, tuple))
            and len(point) >= 2
            and all(isinstance(coord, (int, float)) for coord in point[:2])
            for point in value
        )

    @staticmethod
    def _estimate_split(sample_count: int) -> Dict[str, int]:
        if sample_count <= 0:
            return {"train": 0, "validation": 0}
        if sample_count < 5:
            return {"train": sample_count, "validation": sample_count}
        train_count = int(sample_count * 0.8)
        return {
            "train": train_count,
            "validation": sample_count - train_count,
        }
