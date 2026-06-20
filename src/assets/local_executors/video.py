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
class VideoStreamInfo:
    fps: float
    width: int
    height: int
    reported_frame_count: int


@dataclass(frozen=True)
class VideoTranscodeResult:
    input_frame_count: int
    output_frame_count: int


class VideoNormalizeExecutor:
    """Transcode local videos into one deterministic MP4 handoff asset."""

    def execute(
        self,
        *,
        asset: Dict[str, Any],
        job: Dict[str, Any],
        binding: Dict[str, Any],
        output_dir: Path,
    ) -> LocalProcessingOutput:
        source_path = resolve_local_input_path(asset.get("uri"))
        input_size_bytes = source_path.stat().st_size
        _validate_source_file(source_path, input_size_bytes, binding)

        parameters = job.get("parameters") or {}
        frame_step = positive_int(parameters.get("frame_step"), "frame_step")
        max_input_frames = positive_int(
            binding.get("max_input_frames"),
            "max_input_frames",
        )
        max_duration_seconds = _positive_float(
            binding.get("max_duration_seconds"),
            "max_duration_seconds",
        )
        max_width = positive_int(binding.get("max_width"), "max_width")
        max_height = positive_int(binding.get("max_height"), "max_height")
        minimum_fps = _positive_float(binding.get("minimum_fps"), "minimum_fps")
        output_codec = required_text(binding.get("output_codec"), "output_codec")
        if len(output_codec) != 4:
            raise AssetValidationError("output_codec must contain four characters.")

        source_format = required_text(binding.get("source_format"), "source_format")
        output_format = required_text(binding.get("output_format"), "output_format")
        metadata_key = required_text(binding.get("metadata_key"), "metadata_key")
        output_path = build_output_path(
            source_path=source_path,
            job=job,
            binding=binding,
            output_dir=output_dir,
        )
        temp_path = _build_temp_path(output_path, binding)

        try:
            if temp_path.exists():
                temp_path.unlink()
            stream_info, transcode_result = _transcode_video(
                source_path=source_path,
                temp_path=temp_path,
                output_codec=output_codec,
                frame_step=frame_step,
                max_input_frames=max_input_frames,
                max_duration_seconds=max_duration_seconds,
                max_width=max_width,
                max_height=max_height,
                minimum_fps=minimum_fps,
            )
            output_fps = stream_info.fps / frame_step
            _validate_output_video(
                temp_path,
                expected_frame_count=transcode_result.output_frame_count,
                expected_width=stream_info.width,
                expected_height=stream_info.height,
            )
            output_size_bytes = temp_path.stat().st_size
            checksum = _sha256_file(temp_path)
            temp_path.replace(output_path)
        except AssetValidationError:
            raise
        except OSError as exc:
            raise AssetValidationError(
                "Normalized video output could not be written."
            ) from exc
        finally:
            if temp_path.exists():
                temp_path.unlink()

        input_frame_count = transcode_result.input_frame_count
        output_frame_count = transcode_result.output_frame_count
        metrics = {
            "input_size_bytes": input_size_bytes,
            "output_size_bytes": output_size_bytes,
            "input_frame_count": input_frame_count,
            "output_frame_count": output_frame_count,
            "skipped_frame_count": input_frame_count - output_frame_count,
            "frame_reduction_ratio": _reduction_ratio(
                input_frame_count,
                output_frame_count,
            ),
            "frame_step": frame_step,
            "input_fps": stream_info.fps,
            "output_fps": output_fps,
            "input_duration_seconds": input_frame_count / stream_info.fps,
            "output_duration_seconds": output_frame_count / output_fps,
            "input_width": stream_info.width,
            "input_height": stream_info.height,
            "output_width": stream_info.width,
            "output_height": stream_info.height,
            "compression_ratio": input_size_bytes / output_size_bytes,
        }
        return LocalProcessingOutput(
            name=output_path.name,
            uri=str(output_path),
            modality=required_text(binding.get("output_modality"), "output_modality"),
            mime_type=optional_text(binding.get("output_mime_type")),
            checksum=checksum,
            size_bytes=output_size_bytes,
            metadata={
                metadata_key: {
                    "executor": binding["kind"],
                    "job_id": job.get("job_id"),
                    "source_asset_id": asset.get("asset_id"),
                    "source_extension": source_path.suffix.lower(),
                    "source_format": source_format,
                    "output_format": output_format,
                    "output_codec": output_codec,
                    "frame_step": frame_step,
                    "input_frame_count": input_frame_count,
                    "output_frame_count": output_frame_count,
                    "input_fps": stream_info.fps,
                    "output_fps": output_fps,
                    "width": stream_info.width,
                    "height": stream_info.height,
                },
            },
            metrics=metrics,
        )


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


def _build_temp_path(output_path: Path, binding: Dict[str, Any]) -> Path:
    suffix = required_text(binding.get("temp_name_suffix"), "temp_name_suffix")
    normalized_suffix = suffix if suffix.startswith(".") else f".{suffix}"
    temp_path = output_path.with_name(f"{output_path.stem}{normalized_suffix}")
    if not temp_path.resolve().is_relative_to(output_path.parent.resolve()):
        raise AssetValidationError("Local video temporary path escapes output_dir.")
    return temp_path


def _transcode_video(
    *,
    source_path: Path,
    temp_path: Path,
    output_codec: str,
    frame_step: int,
    max_input_frames: int,
    max_duration_seconds: float,
    max_width: int,
    max_height: int,
    minimum_fps: float,
) -> tuple[VideoStreamInfo, VideoTranscodeResult]:
    capture = cv2.VideoCapture(str(source_path))
    writer = None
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
        output_fps = stream_info.fps / frame_step
        if output_fps < minimum_fps:
            raise AssetValidationError(
                "frame_step produces an output frame rate below the configured minimum."
            )
        writer = cv2.VideoWriter(
            str(temp_path),
            cv2.VideoWriter_fourcc(*output_codec),
            output_fps,
            (stream_info.width, stream_info.height),
        )
        if not writer.isOpened():
            raise AssetValidationError(
                "Configured video output codec could not initialize an MP4 writer."
            )
        result = _copy_selected_frames(
            capture=capture,
            writer=writer,
            stream_info=stream_info,
            frame_step=frame_step,
            max_input_frames=max_input_frames,
            max_duration_seconds=max_duration_seconds,
        )
        if result.input_frame_count == 0:
            raise AssetValidationError("Input video contains no decodable frames.")
        return stream_info, result
    finally:
        capture.release()
        if writer is not None:
            writer.release()


def _read_stream_info(
    capture: cv2.VideoCapture,
    minimum_fps: float,
) -> VideoStreamInfo:
    fps = float(capture.get(cv2.CAP_PROP_FPS))
    width = int(capture.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT))
    reported_frame_count = int(capture.get(cv2.CAP_PROP_FRAME_COUNT))
    if not math.isfinite(fps) or fps < minimum_fps:
        raise AssetValidationError("Input video has an invalid frame rate.")
    if width <= 0 or height <= 0:
        raise AssetValidationError("Input video has invalid frame dimensions.")
    return VideoStreamInfo(
        fps=fps,
        width=width,
        height=height,
        reported_frame_count=max(reported_frame_count, 0),
    )


def _validate_stream_limits(
    stream_info: VideoStreamInfo,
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


def _copy_selected_frames(
    *,
    capture: cv2.VideoCapture,
    writer: cv2.VideoWriter,
    stream_info: VideoStreamInfo,
    frame_step: int,
    max_input_frames: int,
    max_duration_seconds: float,
) -> VideoTranscodeResult:
    input_frame_count = 0
    output_frame_count = 0
    while True:
        success, frame = capture.read()
        if not success:
            break
        input_frame_count += 1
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
        if (input_frame_count - 1) % frame_step == 0:
            writer.write(frame)
            output_frame_count += 1
    return VideoTranscodeResult(
        input_frame_count=input_frame_count,
        output_frame_count=output_frame_count,
    )


def _validate_output_video(
    path: Path,
    *,
    expected_frame_count: int,
    expected_width: int,
    expected_height: int,
) -> None:
    if not path.exists() or path.stat().st_size <= 0:
        raise AssetValidationError("Normalized video output was not created.")
    capture = cv2.VideoCapture(str(path))
    try:
        if not capture.isOpened():
            raise AssetValidationError("Normalized video output could not be decoded.")
        width = int(capture.get(cv2.CAP_PROP_FRAME_WIDTH))
        height = int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT))
        decoded_frame_count = 0
        while True:
            success, _frame = capture.read()
            if not success:
                break
            decoded_frame_count += 1
    finally:
        capture.release()
    if decoded_frame_count != expected_frame_count:
        raise AssetValidationError(
            "Normalized video output frame count does not match the written frames."
        )
    if width != expected_width or height != expected_height:
        raise AssetValidationError(
            "Normalized video output dimensions do not match the source video."
        )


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
