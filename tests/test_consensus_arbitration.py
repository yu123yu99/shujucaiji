import pytest

from src.config.config_manager import ConfigManager
from src.processor.consensus_service import ConsensusEvaluator


def test_consensus_arbitration_average_strategy():
    config = ConfigManager()
    config.set("annotation_quality.consensus_iou_threshold", 0.7)
    evaluator = ConsensusEvaluator(config)

    annotations_a = [
        {
            "label": "car",
            "box": [0.1, 0.1, 0.5, 0.5],
            "confidence": 0.9,
            "is_ai": False,
        },
        {
            "label": "pedestrian",
            "box": [0.6, 0.6, 0.8, 0.8],
            "confidence": 0.8,
            "is_ai": False,
        },
    ]
    annotations_b = [
        {
            "label": "car",
            "box": [0.12, 0.12, 0.52, 0.52],
            "confidence": 0.8,
            "is_ai": True,
        },
        {
            "label": "cyclist",
            "box": [0.0, 0.0, 0.2, 0.2],
            "confidence": 0.7,
            "is_ai": False,
        },
    ]

    resolved = evaluator.resolve_consensus(
        annotations_a,
        annotations_b,
        strategy="average",
    )

    assert len(resolved) == 3
    car = next(annotation for annotation in resolved if annotation["label"] == "car")
    assert car["box"][0] == pytest.approx(0.11)
    assert car["box"][2] == pytest.approx(0.51)
    assert car["confidence"] == pytest.approx(0.85)
