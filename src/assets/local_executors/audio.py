from __future__ import annotations

import hashlib
import math
import wave
from pathlib import Path
from typing import Any, Dict

import numpy as np

from src.assets.catalog import AssetValidationError
from src.assets.local_executors.common import (
    build_output_path,
    optional_text,
    positive_int,
    required_text,
    resolve_local_input_path,
)
from src.assets.local_executors.contracts import LocalProcessingOutput


class WavNormalizeExecutor:
    """Normalize uncompressed PCM WAV assets into a consistent handoff format."""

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
        max_input_bytes = positive_int(
            binding.get("max_input_bytes"),
            "max_input_bytes",
        )
        if input_size_bytes > max_input_bytes:
            raise AssetValidationError(
                "Input WAV exceeds local executor size limit."
            )

        parameters = job.get("parameters") or {}
        target_sample_rate = positive_int(
            parameters.get("target_sample_rate"),
            "target_sample_rate",
        )
        target_channels = positive_int(
            parameters.get("target_channels"),
            "target_channels",
        )
        target_sample_width_bits = positive_int(
            parameters.get("target_sample_width_bits"),
            "target_sample_width_bits",
        )
        output_sample_width_bytes = positive_int(
            binding.get("output_sample_width_bytes"),
            "output_sample_width_bytes",
        )
        silence_threshold_dbfs = _bounded_float(
            binding.get("silence_threshold_dbfs"),
            "silence_threshold_dbfs",
            maximum=0.0,
        )
        clipping_threshold_ratio = _bounded_float(
            binding.get("clipping_threshold_ratio"),
            "clipping_threshold_ratio",
            minimum=0.0,
            maximum=1.0,
        )
        if target_sample_width_bits != output_sample_width_bytes * 8:
            raise AssetValidationError(
                "target_sample_width_bits does not match the configured "
                "output_sample_width_bytes."
            )
        if output_sample_width_bytes != 2:
            raise AssetValidationError(
                "The WAV local executor currently requires 16-bit PCM output."
            )

        (
            pcm_frames,
            input_sample_rate,
            input_channels,
            input_sample_width_bytes,
        ) = self._read_pcm_wav(source_path, binding)
        duration_seconds = (
            len(pcm_frames) / input_sample_rate
            if input_sample_rate > 0
            else 0.0
        )
        max_duration_seconds = _positive_float(
            binding.get("max_duration_seconds"),
            "max_duration_seconds",
        )
        if duration_seconds > max_duration_seconds:
            raise AssetValidationError(
                "Input WAV exceeds configured duration limit "
                f"({max_duration_seconds:g} seconds)."
            )

        converted_channels = _convert_channels(
            pcm_frames,
            target_channels=target_channels,
        )
        normalized_frames = _resample_pcm(
            converted_channels,
            input_sample_rate=input_sample_rate,
            output_sample_rate=target_sample_rate,
        )
        output_pcm = np.clip(
            np.rint(normalized_frames),
            -32768,
            32767,
        ).astype("<i2")

        output_path = build_output_path(
            source_path=source_path,
            job=job,
            binding=binding,
            output_dir=output_dir,
        )
        temp_extension = required_text(
            binding.get("temp_extension"),
            "temp_extension",
        )
        if not temp_extension.startswith("."):
            temp_extension = f".{temp_extension}"
        temp_path = output_path.with_name(f"{output_path.name}{temp_extension}")
        try:
            with wave.open(str(temp_path), "wb") as writer:
                writer.setnchannels(target_channels)
                writer.setsampwidth(output_sample_width_bytes)
                writer.setframerate(target_sample_rate)
                writer.writeframes(output_pcm.tobytes(order="C"))
            temp_path.replace(output_path)
        except (OSError, wave.Error) as exc:
            raise AssetValidationError(
                "Normalized PCM WAV output could not be written."
            ) from exc
        finally:
            if temp_path.exists():
                temp_path.unlink()

        output_bytes = output_path.read_bytes()
        checksum = hashlib.sha256(output_bytes).hexdigest()
        quality_metrics = _audio_quality_metrics(
            output_pcm,
            silence_threshold_dbfs=silence_threshold_dbfs,
            clipping_threshold_ratio=clipping_threshold_ratio,
        )
        metadata_key = required_text(binding.get("metadata_key"), "metadata_key")
        return LocalProcessingOutput(
            name=output_path.name,
            uri=str(output_path),
            modality=required_text(binding.get("output_modality"), "output_modality"),
            mime_type=optional_text(binding.get("output_mime_type")),
            checksum=checksum,
            size_bytes=len(output_bytes),
            metadata={
                metadata_key: {
                    "executor": binding["kind"],
                    "job_id": job.get("job_id"),
                    "source_asset_id": asset.get("asset_id"),
                    "source_extension": source_path.suffix.lower(),
                    "source_format": "pcm_wav",
                    "input_sample_rate": input_sample_rate,
                    "input_channels": input_channels,
                    "input_sample_width_bits": input_sample_width_bytes * 8,
                    "output_sample_rate": target_sample_rate,
                    "output_channels": target_channels,
                    "output_sample_width_bits": target_sample_width_bits,
                },
            },
            metrics={
                "input_size_bytes": input_size_bytes,
                "output_size_bytes": len(output_bytes),
                "input_sample_rate": input_sample_rate,
                "output_sample_rate": target_sample_rate,
                "input_channels": input_channels,
                "output_channels": target_channels,
                "input_sample_width_bits": input_sample_width_bytes * 8,
                "output_sample_width_bits": target_sample_width_bits,
                "input_frame_count": len(pcm_frames),
                "output_frame_count": len(output_pcm),
                "duration_seconds": round(duration_seconds, 8),
                **quality_metrics,
            },
        )

    @staticmethod
    def _read_pcm_wav(
        source_path: Path,
        binding: Dict[str, Any],
    ) -> tuple[np.ndarray, int, int, int]:
        try:
            with wave.open(str(source_path), "rb") as reader:
                if reader.getcomptype() != "NONE":
                    raise AssetValidationError(
                        "Input WAV must use uncompressed PCM audio."
                    )
                channels = reader.getnchannels()
                sample_width_bytes = reader.getsampwidth()
                sample_rate = reader.getframerate()
                frame_count = reader.getnframes()
                raw_frames = reader.readframes(frame_count)
        except AssetValidationError:
            raise
        except (EOFError, OSError, wave.Error) as exc:
            raise AssetValidationError(
                "Input audio is not a valid PCM WAV file."
            ) from exc

        allowed_widths = _positive_int_list(
            binding.get("allowed_input_sample_width_bytes"),
            "allowed_input_sample_width_bytes",
        )
        if sample_width_bytes not in allowed_widths:
            raise AssetValidationError(
                f"Input WAV sample width {sample_width_bytes} byte(s) is not allowed."
            )
        max_input_channels = positive_int(
            binding.get("max_input_channels"),
            "max_input_channels",
        )
        if channels > max_input_channels:
            raise AssetValidationError(
                f"Input WAV exceeds configured channel limit ({max_input_channels})."
            )
        if sample_rate <= 0 or channels <= 0:
            raise AssetValidationError(
                "Input audio is not a valid PCM WAV file."
            )
        frames = _decode_pcm_frames(
            raw_frames,
            sample_width_bytes=sample_width_bytes,
            channels=channels,
        )
        if len(frames) != frame_count:
            raise AssetValidationError(
                "Input audio is not a valid PCM WAV file."
            )
        return frames, sample_rate, channels, sample_width_bytes


def _decode_pcm_frames(
    raw_frames: bytes,
    *,
    sample_width_bytes: int,
    channels: int,
) -> np.ndarray:
    frame_width = sample_width_bytes * channels
    if not raw_frames or len(raw_frames) % frame_width != 0:
        raise AssetValidationError(
            "Input audio is not a valid PCM WAV file."
        )

    if sample_width_bytes == 1:
        samples = (
            np.frombuffer(raw_frames, dtype=np.uint8).astype(np.int32) - 128
        ) << 8
    elif sample_width_bytes == 2:
        samples = np.frombuffer(raw_frames, dtype="<i2").astype(np.int32)
    elif sample_width_bytes == 3:
        packed = np.frombuffer(raw_frames, dtype=np.uint8).reshape(-1, 3)
        samples = (
            packed[:, 0].astype(np.int32)
            | (packed[:, 1].astype(np.int32) << 8)
            | (packed[:, 2].astype(np.int32) << 16)
        )
        samples = np.where(
            samples & 0x800000,
            samples - 0x1000000,
            samples,
        ) >> 8
    elif sample_width_bytes == 4:
        samples = (
            np.frombuffer(raw_frames, dtype="<i4").astype(np.int64) >> 16
        ).astype(np.int32)
    else:
        raise AssetValidationError(
            f"Unsupported PCM sample width: {sample_width_bytes} byte(s)."
        )
    return samples.reshape(-1, channels)


def _convert_channels(
    frames: np.ndarray,
    *,
    target_channels: int,
) -> np.ndarray:
    input_channels = frames.shape[1]
    if target_channels == input_channels:
        return frames.astype(np.float64)
    mono = frames.astype(np.float64).mean(axis=1, keepdims=True)
    if target_channels == 1:
        return mono
    if target_channels == 2:
        if input_channels == 1:
            return np.repeat(frames.astype(np.float64), 2, axis=1)
        return np.repeat(mono, 2, axis=1)
    raise AssetValidationError(
        "target_channels must be either 1 or 2."
    )


def _resample_pcm(
    frames: np.ndarray,
    *,
    input_sample_rate: int,
    output_sample_rate: int,
) -> np.ndarray:
    if input_sample_rate == output_sample_rate:
        return frames
    input_frame_count = len(frames)
    output_frame_count = max(
        1,
        int(round(input_frame_count * output_sample_rate / input_sample_rate)),
    )
    if input_frame_count == 1:
        return np.repeat(frames, output_frame_count, axis=0)
    input_positions = np.arange(input_frame_count, dtype=np.float64)
    output_positions = np.linspace(
        0,
        input_frame_count - 1,
        output_frame_count,
        dtype=np.float64,
    )
    return np.column_stack([
        np.interp(output_positions, input_positions, frames[:, channel])
        for channel in range(frames.shape[1])
    ])


def _audio_quality_metrics(
    frames: np.ndarray,
    *,
    silence_threshold_dbfs: float,
    clipping_threshold_ratio: float,
) -> Dict[str, float]:
    samples = frames.astype(np.int32)
    absolute = np.abs(samples)
    peak_ratio = float(absolute.max(initial=0) / 32768.0)
    rms_ratio = float(
        math.sqrt(float(np.mean(samples.astype(np.float64) ** 2))) / 32768.0
    )
    frame_peaks = absolute.max(axis=1) if len(samples) else np.array([], dtype=np.int32)
    silence_threshold = (10.0 ** (silence_threshold_dbfs / 20.0)) * 32768.0
    clipping_threshold = clipping_threshold_ratio * 32768.0
    silent_ratio = (
        float(np.mean(frame_peaks <= silence_threshold))
        if len(frame_peaks)
        else 0.0
    )
    clipped_ratio = (
        float(np.mean(frame_peaks >= clipping_threshold))
        if len(frame_peaks)
        else 0.0
    )
    return {
        "peak_amplitude_ratio": round(peak_ratio, 8),
        "rms_amplitude_ratio": round(rms_ratio, 8),
        "silent_frame_ratio": round(silent_ratio, 8),
        "clipped_frame_ratio": round(clipped_ratio, 8),
    }


def _positive_float(value: Any, label: str) -> float:
    resolved = float(value)
    if not math.isfinite(resolved) or resolved <= 0:
        raise AssetValidationError(f"{label} must be a positive finite number.")
    return resolved


def _bounded_float(
    value: Any,
    label: str,
    *,
    minimum: float | None = None,
    maximum: float | None = None,
) -> float:
    resolved = float(value)
    if not math.isfinite(resolved):
        raise AssetValidationError(f"{label} must be finite.")
    if minimum is not None and resolved < minimum:
        raise AssetValidationError(f"{label} must be at least {minimum}.")
    if maximum is not None and resolved > maximum:
        raise AssetValidationError(f"{label} must be at most {maximum}.")
    return resolved


def _positive_int_list(value: Any, label: str) -> list[int]:
    if not isinstance(value, list) or not value:
        raise AssetValidationError(f"{label} must be a non-empty list.")
    return [positive_int(item, label) for item in value]
