import json
import os
import shutil
import uuid

import pytest

from src.integration.dataset_readiness import DatasetReadinessService


class FakeConfig:
    def __init__(self, minimum_samples=3):
        self.values = {
            "training_preparation.minimum_samples": minimum_samples,
        }

    def get(self, key, default=None):
        return self.values.get(key, default)


class FakeDB:
    def __init__(self, rows):
        self.rows = rows

    def get_labeled_dataset(self, task_type):
        return list(self.rows.get(task_type, []))


@pytest.fixture
def sample_image_path():
    root = os.path.abspath(os.path.join(".tmp", "pytest", f"readiness_{uuid.uuid4().hex}"))
    os.makedirs(root, exist_ok=True)
    image_path = os.path.join(root, "sample.jpg")
    with open(image_path, "wb") as handle:
        handle.write(b"sample")
    try:
        yield image_path
    finally:
        shutil.rmtree(root, ignore_errors=True)


def test_classification_readiness_matches_training_sample_semantics(sample_image_path):
    rows = [
        {
            "local_path": sample_image_path,
            "label": label,
            "box": None,
            "polygon": None,
        }
        for label in ("accepted", "accepted", "rejected")
    ]

    report = DatasetReadinessService(FakeConfig()).evaluate(
        FakeDB({"classification": rows}),
        task_type="classification",
        label_map={"accepted": 0, "rejected": 1},
    )

    assert report["ready"] is True
    assert report["annotated_images"] == 1
    assert report["annotation_count"] == 3
    assert report["usable_samples"] == 3
    assert report["class_distribution"] == {"accepted": 2, "rejected": 1}
    assert report["estimated_split"] == {"train": 3, "validation": 3}
    assert report["blockers"] == []


def test_readiness_reports_missing_files_and_unmapped_labels(sample_image_path):
    missing_path = os.path.join(os.path.dirname(sample_image_path), "missing.jpg")
    rows = [
        {"local_path": sample_image_path, "label": "mapped", "box": None, "polygon": None},
        {"local_path": missing_path, "label": "mapped", "box": None, "polygon": None},
        {"local_path": sample_image_path, "label": "unknown", "box": None, "polygon": None},
    ]

    report = DatasetReadinessService(FakeConfig(minimum_samples=2)).evaluate(
        FakeDB({"classification": rows}),
        task_type="classification",
        label_map={"mapped": 0, "unused": 1},
    )

    assert report["ready"] is False
    assert report["usable_samples"] == 1
    assert report["missing_file_annotations"] == 1
    assert report["unmapped_labels"] == ["unknown"]
    assert report["unused_label_map_entries"] == ["unused"]
    assert any("至少需要 2 个可用样本" in item for item in report["blockers"])
    assert any("1 条标注对应的图片文件不存在" in item for item in report["warnings"])


@pytest.mark.parametrize(
    ("task_type", "valid_geometry", "invalid_geometry"),
    [
        ("detection", json.dumps([0.1, 0.2, 0.5, 0.6]), None),
        ("segmentation", json.dumps([[0.1, 0.1], [0.8, 0.1], [0.4, 0.8]]), json.dumps([[0.1, 0.1]])),
    ],
)
def test_spatial_tasks_count_unique_images_with_valid_geometry(
    sample_image_path,
    task_type,
    valid_geometry,
    invalid_geometry,
):
    valid_row = {
        "local_path": sample_image_path,
        "label": "object",
        "box": valid_geometry if task_type == "detection" else None,
        "polygon": valid_geometry if task_type == "segmentation" else None,
    }
    duplicate_row = dict(valid_row)
    invalid_row = {
        "local_path": sample_image_path,
        "label": "object",
        "box": invalid_geometry if task_type == "detection" else None,
        "polygon": invalid_geometry if task_type == "segmentation" else None,
    }

    report = DatasetReadinessService(FakeConfig(minimum_samples=1)).evaluate(
        FakeDB({task_type: [valid_row, duplicate_row, invalid_row]}),
        task_type=task_type,
        label_map={"object": 0},
    )

    assert report["ready"] is True
    assert report["usable_samples"] == 1
    assert report["invalid_annotation_count"] == 1


def test_readiness_rejects_invalid_label_map(sample_image_path):
    rows = [
        {"local_path": sample_image_path, "label": "a", "box": None, "polygon": None},
        {"local_path": sample_image_path, "label": "b", "box": None, "polygon": None},
        {"local_path": sample_image_path, "label": "a", "box": None, "polygon": None},
    ]

    report = DatasetReadinessService(FakeConfig()).evaluate(
        FakeDB({"classification": rows}),
        task_type="classification",
        label_map={"a": 0, "b": 0},
    )

    assert report["ready"] is False
    assert any("类别 ID 必须唯一" in item for item in report["blockers"])
