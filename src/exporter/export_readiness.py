import os
from collections import Counter
from typing import Any, Dict, Iterable, List, Mapping, Sequence


SUPPORTED_EXPORT_FORMATS = ("coco", "yolo", "voc", "kitti", "nuscenes", "imagenet")


_SPATIAL_FORMATS = {"coco", "yolo", "voc", "kitti", "nuscenes"}
_THREED_FORMATS = {"kitti", "nuscenes"}
_SPATIAL_TYPES = {"detection", "segmentation", "3d_lidar", "lidar", "lidar_3d"}


class ExportReadinessService:
    """Evaluate whether the current labeled dataset can produce a useful export."""

    def __init__(self, config):
        self.config = config

    def evaluate(self, db, format_type: str) -> Dict[str, Any]:
        fmt = (format_type or "").lower()
        if fmt not in SUPPORTED_EXPORT_FORMATS:
            raise ValueError(
                f"Unsupported export format: {format_type}. "
                f"Supported formats are: {', '.join(SUPPORTED_EXPORT_FORMATS)}"
            )

        images = self._get_images(db)
        report = self._empty_report(fmt, len(images))

        if fmt == "imagenet":
            self._evaluate_imagenet(db, images, report)
        elif fmt in _SPATIAL_FORMATS:
            self._evaluate_spatial(db, images, report, fmt)

        if report["usable_images"] == 0:
            report["blockers"].append(
                f"No usable annotations are available for {fmt.upper()} export."
            )

        if report["missing_file_images"]:
            report["warnings"].append(
                f"{report['missing_file_images']} labeled image file(s) are missing on disk."
            )

        if report["invalid_annotation_count"]:
            report["warnings"].append(
                f"{report['invalid_annotation_count']} annotation(s) have invalid geometry and will be skipped."
            )

        report["ready"] = not report["blockers"]
        report["class_count"] = len(report["class_distribution"])
        return report

    def _empty_report(self, fmt: str, image_count: int) -> Dict[str, Any]:
        required_types = ["classification"] if fmt == "imagenet" else sorted(_SPATIAL_TYPES)
        return {
            "format": fmt,
            "ready": False,
            "required_annotation_types": required_types,
            "total_images": image_count,
            "available_images": 0,
            "annotated_images": 0,
            "usable_images": 0,
            "annotation_count": 0,
            "class_count": 0,
            "class_distribution": {},
            "missing_file_images": 0,
            "invalid_annotation_count": 0,
            "blockers": [],
            "warnings": [],
        }

    def _get_images(self, db) -> List[Dict[str, Any]]:
        try:
            return list(db.get_all_images(include_missing=True))
        except TypeError:
            return list(db.get_all_images())

    def _evaluate_imagenet(self, db, images: Iterable[Dict[str, Any]], report: Dict[str, Any]) -> None:
        distribution = Counter()
        for image in images:
            available = self._image_available(image)
            if available:
                report["available_images"] += 1

            labels = self._classification_labels(db, image.get("id"))
            if labels:
                report["annotated_images"] += 1
            if labels and not available:
                report["missing_file_images"] += 1
                continue

            if labels:
                report["usable_images"] += 1
                report["annotation_count"] += len(labels)
                distribution.update(labels)

        report["class_distribution"] = dict(sorted(distribution.items()))

    def _evaluate_spatial(
        self,
        db,
        images: Iterable[Dict[str, Any]],
        report: Dict[str, Any],
        fmt: str,
    ) -> None:
        distribution = Counter()
        for image in images:
            available = self._image_available(image)
            if available:
                report["available_images"] += 1

            image_id = image.get("id")
            annotations = [
                annotation for annotation in db.get_annotations_for_image(image_id)
                if annotation.get("annotation_type") in _SPATIAL_TYPES
            ]
            if fmt in _THREED_FORMATS:
                annotations.extend(self._lidar_annotations(db, image_id))

            if annotations:
                report["annotated_images"] += 1
            if annotations and not available:
                report["missing_file_images"] += 1

            valid_labels = []
            for annotation in annotations:
                if not annotation.get("label"):
                    report["invalid_annotation_count"] += 1
                    continue
                if not self._has_valid_spatial_geometry(annotation):
                    report["invalid_annotation_count"] += 1
                    continue
                valid_labels.append(str(annotation["label"]))

            if valid_labels and not available:
                continue

            if valid_labels:
                report["usable_images"] += 1
                report["annotation_count"] += len(valid_labels)
                distribution.update(valid_labels)

        report["class_distribution"] = dict(sorted(distribution.items()))

    def _lidar_annotations(self, db, image_id: int) -> List[Dict[str, Any]]:
        getter = getattr(db, "get_lidar_annotations", None)
        if not getter:
            return []

        return [
            {
                "annotation_type": "3d_lidar",
                "label": annotation.get("label"),
                "box_pos": annotation.get("box_pos"),
                "box_size": annotation.get("box_size"),
                "box_yaw": annotation.get("box_yaw"),
            }
            for annotation in getter(image_id)
        ]

    def _classification_labels(self, db, image_id: int) -> List[str]:
        history = db.get_annotation_history(image_id, "classification")
        if not history:
            return []
        latest = history[0].get("annotations", [])
        return [
            str(annotation.get("label", "")).strip()
            for annotation in latest
            if str(annotation.get("label", "")).strip()
        ]

    def _image_available(self, image: Dict[str, Any]) -> bool:
        if image.get("file_available") is False:
            return False
        local_path = image.get("local_path")
        return bool(local_path and os.path.exists(local_path))

    def _has_valid_spatial_geometry(self, annotation: Dict[str, Any]) -> bool:
        ann_type = annotation.get("annotation_type")
        polygon = annotation.get("polygon")
        box = annotation.get("box")
        if ann_type == "segmentation":
            return self._is_valid_polygon(polygon)
        if ann_type in {"3d_lidar", "lidar", "lidar_3d"}:
            return self._is_valid_lidar_box(annotation)
        return self._is_valid_box(box) or self._is_valid_polygon(polygon)

    def _is_valid_lidar_box(self, annotation: Dict[str, Any]) -> bool:
        return (
            self._is_numeric_mapping(annotation.get("box_pos"), ("x", "y", "z"))
            and self._is_numeric_mapping(annotation.get("box_size"), ("w", "h", "d"))
            and isinstance(annotation.get("box_yaw"), (int, float))
        )

    def _is_valid_box(self, value: Any) -> bool:
        return self._is_numeric_sequence(value, 4)

    def _is_valid_polygon(self, value: Any) -> bool:
        if not isinstance(value, Sequence) or isinstance(value, (str, bytes)) or len(value) < 3:
            return False
        return all(self._is_numeric_sequence(point, 2) for point in value)

    def _is_numeric_sequence(self, value: Any, length: int) -> bool:
        if not isinstance(value, Sequence) or isinstance(value, (str, bytes)) or len(value) != length:
            return False
        return all(isinstance(item, (int, float)) for item in value)

    def _is_numeric_mapping(self, value: Any, keys: Sequence[str]) -> bool:
        if not isinstance(value, Mapping):
            return False
        return all(isinstance(value.get(key), (int, float)) for key in keys)
