import os
import shutil
import uuid

import pytest

from src.exporter.export_readiness import ExportReadinessService


class FakeConfig:
    def get(self, key, default=None):
        return default


class FakeDB:
    def __init__(self, images, annotations=None, classification_history=None, lidar_annotations=None):
        self.images = images
        self.annotations = annotations or {}
        self.classification_history = classification_history or {}
        self.lidar_annotations = lidar_annotations or {}

    def get_all_images(self, include_missing=True):
        return list(self.images)

    def get_annotations_for_image(self, image_id):
        return list(self.annotations.get(image_id, []))

    def get_annotation_history(self, image_id, annotation_type):
        if annotation_type != "classification":
            return []
        return list(self.classification_history.get(image_id, []))

    def get_lidar_annotations(self, image_id):
        return list(self.lidar_annotations.get(image_id, []))


@pytest.fixture
def sample_paths():
    root = os.path.abspath(os.path.join(".tmp", "pytest", f"export_readiness_{uuid.uuid4().hex}"))
    os.makedirs(root, exist_ok=True)
    image_path = os.path.join(root, "sample.jpg")
    with open(image_path, "wb") as handle:
        handle.write(b"sample")
    try:
        yield {"root": root, "image_path": image_path, "missing_path": os.path.join(root, "missing.jpg")}
    finally:
        shutil.rmtree(root, ignore_errors=True)


def test_imagenet_readiness_counts_classification_history(sample_paths):
    image = {"id": 1, "filename": "sample.jpg", "local_path": sample_paths["image_path"]}
    db = FakeDB(
        [image],
        classification_history={
            1: [{
                "version": 1,
                "annotations": [{"label": "cat"}, {"label": "dog"}],
            }],
        },
    )

    report = ExportReadinessService(FakeConfig()).evaluate(db, "imagenet")

    assert report["ready"] is True
    assert report["format"] == "imagenet"
    assert report["usable_images"] == 1
    assert report["annotation_count"] == 2
    assert report["class_distribution"] == {"cat": 1, "dog": 1}
    assert report["blockers"] == []


def test_detection_readiness_rejects_missing_and_invalid_geometry(sample_paths):
    images = [
        {"id": 1, "filename": "ok.jpg", "local_path": sample_paths["image_path"]},
        {"id": 2, "filename": "missing.jpg", "local_path": sample_paths["missing_path"]},
    ]
    db = FakeDB(
        images,
        annotations={
            1: [{"annotation_type": "detection", "label": "car", "box": [0.1, 0.2, 0.8, 0.9]}],
            2: [{"annotation_type": "detection", "label": "car", "box": [0.1, 0.2]}],
        },
    )

    report = ExportReadinessService(FakeConfig()).evaluate(db, "yolo")

    assert report["ready"] is True
    assert report["usable_images"] == 1
    assert report["missing_file_images"] == 1
    assert report["invalid_annotation_count"] == 1
    assert report["warnings"]


def test_readiness_blocks_empty_export(sample_paths):
    image = {"id": 1, "filename": "sample.jpg", "local_path": sample_paths["image_path"]}
    db = FakeDB([image], annotations={1: []})

    report = ExportReadinessService(FakeConfig()).evaluate(db, "coco")

    assert report["ready"] is False
    assert report["usable_images"] == 0
    assert any("No usable annotations" in item for item in report["blockers"])


@pytest.mark.parametrize("format_type", ["kitti", "nuscenes"])
def test_3d_export_readiness_accepts_lidar_only_annotations(sample_paths, format_type):
    image = {"id": 1, "filename": "sample.jpg", "local_path": sample_paths["image_path"]}
    db = FakeDB(
        [image],
        lidar_annotations={
            1: [{
                "label": "car",
                "box_pos": {"x": 0.5, "y": 1.2, "z": -0.6},
                "box_size": {"w": 1.5, "h": 2.5, "d": 1.4},
                "box_yaw": 0.45,
            }],
        },
    )

    report = ExportReadinessService(FakeConfig()).evaluate(db, format_type)

    assert report["ready"] is True
    assert report["usable_images"] == 1
    assert report["annotation_count"] == 1
    assert report["class_distribution"] == {"car": 1}


def test_unknown_export_format_is_rejected(sample_paths):
    image = {"id": 1, "filename": "sample.jpg", "local_path": sample_paths["image_path"]}

    with pytest.raises(ValueError, match="Unsupported export format"):
        ExportReadinessService(FakeConfig()).evaluate(FakeDB([image]), "unknown")
