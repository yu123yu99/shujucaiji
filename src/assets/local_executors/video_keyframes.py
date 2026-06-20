from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict

import cv2

from src.assets.catalog import AssetValidationError
from src.assets.local_executors.common import (
    build_output_path,
    normalize_extension_list,
    optional_text,
    positive_int,
    required_text,
    required_text_list,
    resolve_local_input_path,
)
from src.assets.local_executors.contracts import LocalProcessingOutput


@dataclass(frozen=True)
class VideoKeyframeStreamInfo:
    fps: float
    width: int
    height: int
    reported_frame_count: int


@dataclass(frozen=True)
class ExtractedVideoKeyframe:
    frame_index: int
    sequence_index: int
    timestamp_seconds: float
    path: Path
    checksum: str
    size_bytes: int


class VideoKeyframeExtractExecutor:
    """Extract local video frames into traceable image assets."""

    def execute(
        self,
        *,
        asset: Dict[str, Any],
        job: Dict[str, Any],
        binding: Dict[str, Any],
        output_dir: Path,
    ) -> list[LocalProcessingOutput]:
        source_path = resolve_local_input_path(asset.get("uri"))
        input_size_bytes = source_path.stat().st_size
        _validate_source_file(source_path, input_size_bytes, binding)

        parameters = job.get("parameters") or {}
        frame_step = positive_int(parameters.get("frame_step"), "frame_step")
        max_input_frames = positive_int(
            binding.get("max_input_frames"),
            "max_input_frames",
        )
        max_output_frames = positive_int(
            binding.get("max_output_frames"),
            "max_output_frames",
        )
        max_duration_seconds = _positive_float(
            binding.get("max_duration_seconds"),
            "max_duration_seconds",
        )
        max_width = positive_int(binding.get("max_width"), "max_width")
        max_height = positive_int(binding.get("max_height"), "max_height")
        minimum_fps = _positive_float(binding.get("minimum_fps"), "minimum_fps")
        jpeg_quality = _bounded_int(
            binding.get("jpeg_quality"),
            "jpeg_quality",
            minimum=1,
            maximum=100,
        )
        frame_index_width = positive_int(
            binding.get("frame_index_width"),
            "frame_index_width",
        )
        source_format = required_text(binding.get("source_format"), "source_format")
        output_format = required_text(binding.get("output_format"), "output_format")
        metadata_key = required_text(binding.get("metadata_key"), "metadata_key")

        stream_info, input_frame_count, records = _extract_keyframes(
            source_path=source_path,
            job=job,
            binding=binding,
            output_dir=output_dir,
            frame_step=frame_step,
            max_input_frames=max_input_frames,
            max_output_frames=max_output_frames,
            max_duration_seconds=max_duration_seconds,
            max_width=max_width,
            max_height=max_height,
            minimum_fps=minimum_fps,
            jpeg_quality=jpeg_quality,
            frame_index_width=frame_index_width,
        )
        output_size_bytes = sum(record.size_bytes for record in records)
        output_frame_count = len(records)
        metrics = {
            "input_size_bytes": input_size_bytes,
            "output_size_bytes": output_size_bytes,
            "input_frame_count": input_frame_count,
            "output_frame_count": output_frame_count,
            "output_asset_count": output_frame_count,
            "skipped_frame_count": input_frame_count - output_frame_count,
            "frame_reduction_ratio": _reduction_ratio(
                input_frame_count,
                output_frame_count,
            ),
            "frame_step": frame_step,
            "input_fps": stream_info.fps,
            "input_duration_seconds": input_frame_count / stream_info.fps,
            "input_width": stream_info.width,
            "input_height": stream_info.height,
            "output_width": stream_info.width,
            "output_height": stream_info.height,
            "compression_ratio": (
                input_size_bytes / output_size_bytes
                if output_size_bytes > 0
                else 0.0
            ),
        }
        return [
            LocalProcessingOutput(
                name=record.path.name,
                uri=str(record.path),
                modality=required_text(
                    binding.get("output_modality"),
                    "output_modality",
                ),
                mime_type=optional_text(binding.get("output_mime_type")),
                checksum=record.checksum,
                size_bytes=record.size_bytes,
                metadata={
                    metadata_key: {
                        "executor": binding["kind"],
                        "job_id": job.get("job_id"),
                        "source_asset_id": asset.get("asset_id"),
                        "source_extension": source_path.suffix.lower(),
                        "source_format": source_format,
                        "output_format": output_format,
                        "frame_step": frame_step,
                        "frame_index": record.frame_index,
                        "output_sequence_index": record.sequence_index,
                        "timestamp_seconds": record.timestamp_seconds,
                        "input_fps": stream_info.fps,
                        "width": stream_info.width,
                        "height": stream_info.height,
                    },
                },
                metrics=metrics,
            )
            for record in records
        ]


def _extract_keyframes(
    *,
    source_path: Path,
    job: Dict[str, Any],
    binding: Dict[str, Any],
    output_dir: Path,
    frame_step: int,
    max_input_frames: int,
    max_output_frames: int,
    max_duration_seconds: float,
    max_width: int,
    max_height: int,
    minimum_fps: float,
    jpeg_quality: int,
    frame_index_width: int,
) -> tuple[VideoKeyframeStreamInfo, int, list[ExtractedVideoKeyframe]]:
    capture = cv2.VideoCapture(str(source_path))
    created_paths: list[Path] = []
    temp_paths: list[Path] = []
    try:
        if not capture.isOpened():
            raise AssetValidationError("Input video could not be opened or decoded.")
        stream_info = _read_stream_info(capture, minimum_fps)
        _validate_stream_limits(
            stream_info,
            max_input_frames=max_input_frames,
            max_duration_seconds=max_duration_seconds,
            max_width=max_width,
            max_height=max_height,
        )
        records: list[ExtractedVideoKeyframe] = []
        input_frame_count = 0
        while True:
            success, frame = capture.read()
            if not success:
                break
            input_frame_count += 1
            _validate_decoded_frame(
                frame,
                input_frame_count=input_frame_count,
                stream_info=stream_info,
                max_input_frames=max_input_frames,
                max_duration_seconds=max_duration_seconds,
            )
            frame_index = input_frame_count - 1
            if frame_index % frame_step != 0:
                continue
            if len(records) >= max_output_frames:
                raise AssetValidationError(
                    "Extracted video keyframe count exceeds the configured limit."
                )
            output_path = build_output_path(
                source_path=source_path,
                job=job,
                binding=binding,
                output_dir=output_dir,
                extra_values={
                    "frame_index": str(frame_index).zfill(frame_index_width),
                    "sequence_index": str(len(records)).zfill(frame_index_width),
                },
            )
            temp_path = _build_temp_path(output_path, binding)
            temp_paths.append(temp_path)
            if temp_path.exists():
                temp_path.unlink()
            if not cv2.imwrite(
                str(temp_path),
                frame,
                [cv2.IMWRITE_JPEG_QUALITY, jpeg_quality],
            ):
                raise AssetValidationError("Video keyframe image could not be written.")
            _validate_output_image(
                temp_path,
                expected_width=stream_info.width,
                expected_height=stream_info.height,
            )
            checksum = _sha256_file(temp_path)
            size_bytes = temp_path.stat().st_size
            temp_path.replace(output_path)
            created_paths.append(output_path)
            records.append(
                ExtractedVideoKeyframe(
                    frame_index=frame_index,
                    sequence_index=len(records),
                    timestamp_seconds=frame_index / stream_info.fps,
                    path=output_path,
                    checksum=checksum,
                    size_bytes=size_bytes,
                )
            )
        if input_frame_count == 0:
            raise AssetValidationError("Input video contains no decodable frames.")
        if not records:
            raise AssetValidationError("No video keyframes were extracted.")
        return stream_info, input_frame_count, records
    except Exception:
        _cleanup_paths([*temp_paths, *created_paths])
        raise
    finally:
        capture.release()


def _validate_source_file(
    source_path: Path,
    input_size_bytes: int,
    binding: Dict[str, Any],
) -> None:
    max_input_bytes = positive_int(binding.get("max_input_bytes"), "max_input_bytes")
    if input_size_bytes > max_input_bytes:
        raise AssetValidationError("Input video exceeds local executor size limit.")
    allowed_extensions = normalize_extension_list(
        required_text_list(
            binding.get("allowed_input_extensions"),
            "allowed_input_extensions",
        )
    )
    source_extension = source_path.suffix.lower()
    if source_extension not in allowed_extensions:
        raise AssetValidationError(
            f"Input video extension '{source_extension}' is not allowed."
        )


def _read_stream_info(
    capture: cv2.VideoCapture,
    minimum_fps: float,
) -> VideoKeyframeStreamInfo:
    fps = float(capture.get(cv2.CAP_PROP_FPS))
    width = int(capture.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT))
    reported_frame_count = int(capture.get(cv2.CAP_PROP_FRAME_COUNT))
    if not math.isfinite(fps) or fps < minimum_fps:
        raise AssetValidationError("Input video has an invalid frame rate.")
    if width <= 0 or height <= 0:
        raise AssetValidationError("Input video has invalid frame dimensions.")
    return VideoKeyframeStreamInfo(
        fps=fps,
        width=width,
        height=height,
        reported_frame_count=max(reported_frame_count, 0),
    )


def _validate_stream_limits(
    stream_info: VideoKeyframeStreamInfo,
    *,
    max_input_frames: int,
    max_duration_seconds: float,
    max_width: int,
    max_height: int,
) -> None:
    if stream_info.width > max_width or stream_info.height > max_height:
        raise AssetValidationError(
            "Input video dimensions exceed the configured local executor limit."
        )
    if stream_info.reported_frame_count > max_input_frames:
        raise AssetValidationError(
            "Input video frame count exceeds the configured local executor limit."
        )
    if (
        stream_info.reported_frame_count > 0
        and stream_info.reported_frame_count / stream_info.fps > max_duration_seconds
    ):
        raise AssetValidationError(
            "Input video duration exceeds the configured local executor limit."
        )


def _validate_decoded_frame(
    frame: Any,
    *,
    input_frame_count: int,
    stream_info: VideoKeyframeStreamInfo,
    max_input_frames: int,
    max_duration_seconds: float,
) -> None:
    if input_frame_count > max_input_frames:
        raise AssetValidationError(
            "Input video frame count exceeds the configured local executor limit."
        )
    if input_frame_count / stream_info.fps > max_duration_seconds:
        raise AssetValidationError(
            "Input video duration exceeds the configured local executor limit."
        )
    if frame.shape[:2] != (stream_info.height, stream_info.width):
        raise AssetValidationError(
            "Input video contains inconsistent frame dimensions."
        )


def _build_temp_path(output_path: Path, binding: Dict[str, Any]) -> Path:
    suffix = required_text(binding.get("temp_name_suffix"), "temp_name_suffix")
    normalized_suffix = suffix if suffix.startswith(".") else f".{suffix}"
    temp_path = output_path.with_name(
        f"{output_path.stem}{normalized_suffix}{output_path.suffix}"
    )
    if not temp_path.resolve().is_relative_to(output_path.parent.resolve()):
        raise AssetValidationError("Local video keyframe temporary path escapes output_dir.")
    return temp_path


def _validate_output_image(
    path: Path,
    *,
    expected_width: int,
    expected_height: int,
) -> None:
    if not path.exists() or path.stat().st_size <= 0:
        raise AssetValidationError("Video keyframe output was not created.")
    image = cv2.imread(str(path))
    if image is None:
        raise AssetValidationError("Video keyframe output could not be decoded.")
    if image.shape[:2] != (expected_height, expected_width):
        raise AssetValidationError(
            "Video keyframe output dimensions do not match the source video."
        )


def _cleanup_paths(paths: list[Path]) -> None:
    for path in paths:
        try:
            if path.exists():
                path.unlink()
        except OSError:
            continue


def _sha256_file(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _reduction_ratio(input_count: int, output_count: int) -> float:
    if input_count <= 0:
        return 0.0
    return 1.0 - (output_count / input_count)


def _positive_float(value: Any, label: str) -> float:
    try:
        resolved = float(value)
    except (TypeError, ValueError) as exc:
        raise AssetValidationError(f"{label} must be a number.") from exc
    if not math.isfinite(resolved) or resolved <= 0.0:
        raise AssetValidationError(f"{label} must be a positive finite number.")
    return resolved


def _bounded_int(value: Any, label: str, *, minimum: int, maximum: int) -> int:
    resolved = positive_int(value, label)
    if resolved < minimum or resolved > maximum:
        raise AssetValidationError(
            f"{label} must be between {minimum} and {maximum}."
        )
    return resolved
