from pathlib import Path

import yaml


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def read_text(relative_path: str) -> str:
    return (PROJECT_ROOT / relative_path).read_text(encoding="utf-8")


def test_lidar_inference_defaults_are_generic_and_config_driven():
    config = yaml.safe_load(read_text("config.yaml"))
    lidar_config = config["lidar_predictor"]

    assert lidar_config["classes"] == ["object", "upright_object", "compact_object"]
    assert lidar_config["default_label"] == "object"
    assert lidar_config["static_template"]["label"] == "object"
    assert len(lidar_config["geometric_profiles"]) >= 3

    source = read_text("src/predictor/lidar_predictor.py")
    projection_source = read_text("src/processor/projection_processor.py")
    assert '["car", "pedestrian", "cyclist"]' not in source
    assert '"label": "car"' not in source
    assert '"pedestrian"' not in source
    assert '"cyclist"' not in source
    assert '"car"' not in projection_source
    assert '"pedestrian"' not in projection_source
    assert '"cyclist"' not in projection_source
    assert "lidar_predictor.static_template.box_size" in projection_source


def test_onnx_and_adapter_defaults_do_not_embed_scene_specific_labels():
    onnx_source = read_text("src/inference/onnx_adapter.py")
    lora_source = read_text("frontend/src/components/LoRAHeadSwapHUD.jsx")
    adapter_config = read_text("frontend/src/config/modelAdapters.js")

    assert "default COCO 80" not in onnx_source
    assert '"label": "car"' not in onnx_source
    assert "detection_peft_car" not in lora_source
    assert "lora_car" not in lora_source
    assert "DEFAULT_ADAPTER_NAME" in adapter_config
    assert "DEFAULT_ADAPTER_PATH" in adapter_config
