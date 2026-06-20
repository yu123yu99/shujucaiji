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


def test_onnx_defaults_do_not_embed_scene_specific_labels_or_model_ops_ui():
    onnx_source = read_text("src/inference/onnx_adapter.py")

    assert "default COCO 80" not in onnx_source
    assert '"label": "car"' not in onnx_source
    assert not (PROJECT_ROOT / "frontend/src/components/LoRAHeadSwapHUD.jsx").exists()
    assert not (PROJECT_ROOT / "frontend/src/config/modelAdapters.js").exists()


def test_wav_normalization_defaults_are_registered_and_config_aligned():
    config = yaml.safe_load(read_text("config.yaml"))
    local_processing = config["assets"]["local_processing"]
    registry = config["assets"]["processing_operator_registry"]["operators"]

    binding = local_processing["operator_bindings"]["normalize_wav"]
    operator = next(item for item in registry if item["name"] == "normalize_wav")

    assert binding["kind"] == "wav_normalize"
    assert binding["output_modality"] == "audio"
    assert binding["output_sample_width_bytes"] == 2
    assert binding["max_input_bytes"] > 0
    assert binding["max_duration_seconds"] > 0
    assert operator["input_modalities"] == ["audio"]
    assert operator["output_modalities"] == ["audio"]
    assert operator["parameter_schema"]["properties"]["target_sample_rate"]["default"] == 16000
    assert operator["parameter_schema"]["properties"]["target_channels"]["default"] == 1
    assert operator["parameter_schema"]["properties"]["target_sample_width_bits"]["default"] == 16


def test_pointcloud_normalization_defaults_are_registered_and_config_aligned():
    config = yaml.safe_load(read_text("config.yaml"))
    local_processing = config["assets"]["local_processing"]
    registry = config["assets"]["processing_operator_registry"]["operators"]

    binding = local_processing["operator_bindings"]["normalize_pointcloud"]
    operator = next(item for item in registry if item["name"] == "normalize_pointcloud")

    assert binding["kind"] == "pointcloud_normalize"
    assert binding["output_modality"] == "pointcloud"
    assert binding["output_mime_type"] == "application/octet-stream"
    assert binding["output_extension"] == ".bin"
    assert binding["input_bin_dimension"] == 4
    assert binding["output_bin_dimension"] == 4
    assert binding["bin_source_format"] == "bin_float32_xyzi"
    assert binding["pcd_ascii_source_format"] == "pcd_ascii"
    assert binding["output_format"] == "bin_float32_xyzi"
    assert binding["pcd_encoding"] == "utf-8"
    assert binding["pcd_required_fields"] == ["x", "y", "z", "intensity"]
    assert binding["pcd_supported_data_modes"] == ["ascii"]
    assert binding["max_input_bytes"] > 0
    assert ".bin" in binding["allowed_input_extensions"]
    assert ".pcd" in binding["allowed_input_extensions"]
    assert operator["input_modalities"] == ["pointcloud"]
    assert operator["output_modalities"] == ["pointcloud"]
    assert operator["parameter_schema"]["properties"]["voxel_size"]["default"] == 0.5
    assert operator["parameter_schema"]["properties"]["x_min"]["default"] < 0
    assert operator["parameter_schema"]["properties"]["x_max"]["default"] > 0


def test_video_normalization_defaults_are_registered_and_config_aligned():
    config = yaml.safe_load(read_text("config.yaml"))
    local_processing = config["assets"]["local_processing"]
    registry = config["assets"]["processing_operator_registry"]["operators"]

    binding = local_processing["operator_bindings"]["normalize_video"]
    operator = next(item for item in registry if item["name"] == "normalize_video")

    assert binding["kind"] == "video_normalize"
    assert binding["output_modality"] == "video"
    assert binding["output_mime_type"] == "video/mp4"
    assert binding["output_extension"] == ".mp4"
    assert binding["output_codec"] == "avc1"
    assert binding["output_format"] == "mp4_h264"
    assert binding["max_input_bytes"] > 0
    assert binding["max_duration_seconds"] > 0
    assert binding["max_input_frames"] > 0
    assert binding["max_width"] > 0
    assert binding["max_height"] > 0
    assert binding["minimum_fps"] > 0
    assert ".mp4" in binding["allowed_input_extensions"]
    assert ".avi" in binding["allowed_input_extensions"]
    assert operator["input_modalities"] == ["video"]
    assert operator["output_modalities"] == ["video"]
    frame_step = operator["parameter_schema"]["properties"]["frame_step"]
    assert frame_step["minimum"] == 1
    assert frame_step["maximum"] >= frame_step["default"]
    assert frame_step["default"] == 1
