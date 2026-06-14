from dataclasses import dataclass
from typing import Dict, Optional, Set


TASK_CLASSIFICATION = "classification"
TASK_DETECTION = "detection"
TASK_SEGMENTATION = "segmentation"
TASK_LIDAR_3D = "3d_lidar"

PREDICTION_CLASSIFICATION = "classification"
PREDICTION_DETECTION = "detection"

FINETUNE_TRAINER_CLASSIFICATION = "classification"
FINETUNE_TRAINER_DETECTION = "detection"


@dataclass(frozen=True)
class AnnotationTaskSpec:
    key: str
    display_name: str
    prelabel_prediction_mode: Optional[str] = None
    finetune_trainer_mode: Optional[str] = None
    active_learning_mode: Optional[str] = None


ANNOTATION_TASKS: Dict[str, AnnotationTaskSpec] = {
    TASK_CLASSIFICATION: AnnotationTaskSpec(
        key=TASK_CLASSIFICATION,
        display_name="Image classification",
        prelabel_prediction_mode=PREDICTION_CLASSIFICATION,
        finetune_trainer_mode=FINETUNE_TRAINER_CLASSIFICATION,
        active_learning_mode=TASK_CLASSIFICATION,
    ),
    TASK_DETECTION: AnnotationTaskSpec(
        key=TASK_DETECTION,
        display_name="Object detection",
        prelabel_prediction_mode=PREDICTION_DETECTION,
        finetune_trainer_mode=FINETUNE_TRAINER_DETECTION,
        active_learning_mode=TASK_DETECTION,
    ),
    TASK_SEGMENTATION: AnnotationTaskSpec(
        key=TASK_SEGMENTATION,
        display_name="Instance segmentation",
        finetune_trainer_mode=FINETUNE_TRAINER_DETECTION,
    ),
    TASK_LIDAR_3D: AnnotationTaskSpec(
        key=TASK_LIDAR_3D,
        display_name="3D LiDAR bounding boxes",
    ),
}


API_PREDICTION_PROMPTS = {
    PREDICTION_CLASSIFICATION: (
        "Analyze the image and identify its primary visible object or scene. "
        "Return only JSON in this shape: "
        "{\"label\": \"class_name\", \"confidence\": 0.95}. "
        "Do not include markdown fences, comments, or extra text."
    ),
    PREDICTION_DETECTION: (
        "Detect the main visible objects in the image. Return only a JSON array. "
        "Each item must use this shape: "
        "{\"label\": \"object_name\", \"confidence\": 0.95, "
        "\"box\": [0.12, 0.34, 0.56, 0.78]}. "
        "The box order is [ymin, xmin, ymax, xmax], normalized from 0.0 to 1.0. "
        "Do not include markdown fences, comments, or extra text."
    ),
}


def get_annotation_task(task_type: str) -> Optional[AnnotationTaskSpec]:
    return ANNOTATION_TASKS.get(task_type)


def require_annotation_task(task_type: str) -> AnnotationTaskSpec:
    task = get_annotation_task(task_type)
    if task is None:
        supported = ", ".join(sorted(ANNOTATION_TASKS))
        raise ValueError(f"Unknown annotation task type '{task_type}'. Supported: {supported}")
    return task


def get_prelabel_task_keys() -> Set[str]:
    return {
        task.key
        for task in ANNOTATION_TASKS.values()
        if task.prelabel_prediction_mode is not None
    }


def get_finetune_task_keys() -> Set[str]:
    return {
        task.key
        for task in ANNOTATION_TASKS.values()
        if task.finetune_trainer_mode is not None
    }


def get_prelabel_prediction_mode(task_type: str) -> Optional[str]:
    task = get_annotation_task(task_type)
    return task.prelabel_prediction_mode if task else None


def get_finetune_trainer_mode(task_type: str) -> Optional[str]:
    task = get_annotation_task(task_type)
    return task.finetune_trainer_mode if task else None


def get_api_prediction_prompt(prediction_mode: str) -> str:
    try:
        return API_PREDICTION_PROMPTS[prediction_mode]
    except KeyError as exc:
        supported = ", ".join(sorted(API_PREDICTION_PROMPTS))
        raise ValueError(f"Unknown API prediction mode '{prediction_mode}'. Supported: {supported}") from exc
