from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any, Dict

import numpy as np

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


class PointcloudNormalizeExecutor:
    """Normalize local pointcloud files into a consistent binary handoff asset."""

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
                "Input pointcloud exceeds local executor size limit."
            )

        allowed_extensions = normalize_extension_list(
            required_text_list(
                binding.get("allowed_input_extensions"),
                "allowed_input_extensions",
            )
        )
        source_extension = source_path.suffix.lower()
        if source_extension not in allowed_extensions:
            raise AssetValidationError(
                f"Input pointcloud extension '{source_extension}' is not allowed."
            )

        points, source_format = _read_pointcloud(source_path, binding)
        output_dimension = positive_int(
            binding.get("output_bin_dimension"),
            "output_bin_dimension",
        )
        if points.shape[1] < output_dimension:
            raise AssetValidationError(
                "Input pointcloud does not contain enough fields for output."
            )

        parameters = job.get("parameters") or {}
        voxel_size = _positive_float(parameters.get("voxel_size"), "voxel_size")
        x_range = _parameter_range(parameters, "x")
        y_range = _parameter_range(parameters, "y")
        z_range = _parameter_range(parameters, "z")

        input_bounds = _axis_bounds(points)
        filtered = _passthrough_filter(
            points,
            x_range=x_range,
            y_range=y_range,
            z_range=z_range,
        )
        filtered_bounds = _axis_bounds(filtered)
        downsampled = _voxel_downsample(filtered, voxel_size)
        output_points = downsampled[:, :output_dimension].astype("<f4", copy=False)
        output_bounds = _axis_bounds(output_points)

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
            temp_path.write_bytes(output_points.tobytes(order="C"))
            temp_path.replace(output_path)
        except OSError as exc:
            raise AssetValidationError(
                "Normalized pointcloud output could not be written."
            ) from exc
        finally:
            if temp_path.exists():
                temp_path.unlink()

        output_bytes = output_path.read_bytes()
        checksum = hashlib.sha256(output_bytes).hexdigest()
        input_point_count = int(points.shape[0])
        filtered_point_count = int(filtered.shape[0])
        output_point_count = int(output_points.shape[0])
        output_format = required_text(binding.get("output_format"), "output_format")
        metadata_key = required_text(binding.get("metadata_key"), "metadata_key")
        metrics = {
            "input_size_bytes": input_size_bytes,
            "output_size_bytes": len(output_bytes),
            "input_point_count": input_point_count,
            "filtered_point_count": filtered_point_count,
            "output_point_count": output_point_count,
            "dropped_point_count": input_point_count - filtered_point_count,
            "downsampled_point_count": filtered_point_count - output_point_count,
            "point_reduction_ratio": _point_reduction_ratio(
                input_point_count,
                output_point_count,
            ),
            "voxel_size": voxel_size,
            "x_range": list(x_range),
            "y_range": list(y_range),
            "z_range": list(z_range),
            "input_bounds": input_bounds,
            "filtered_bounds": filtered_bounds,
            "output_bounds": output_bounds,
        }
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
                    "source_extension": source_extension,
                    "source_format": source_format,
                    "output_format": output_format,
                    "input_point_count": input_point_count,
                    "output_point_count": output_point_count,
                    "voxel_size": voxel_size,
                },
            },
            metrics=metrics,
        )


def _read_pointcloud(
    source_path: Path,
    binding: Dict[str, Any],
) -> tuple[np.ndarray, str]:
    source_extension = source_path.suffix.lower()
    if source_extension == ".bin":
        return _read_bin_pointcloud(source_path, binding)
    if source_extension == ".pcd":
        return _read_ascii_pcd(source_path, binding)
    raise AssetValidationError(
        f"Input pointcloud extension '{source_extension}' is not supported."
    )


def _read_bin_pointcloud(
    source_path: Path,
    binding: Dict[str, Any],
) -> tuple[np.ndarray, str]:
    dimension = positive_int(
        binding.get("input_bin_dimension"),
        "input_bin_dimension",
    )
    raw = source_path.read_bytes()
    frame_width = dimension * np.dtype("<f4").itemsize
    if len(raw) % frame_width:
        raise AssetValidationError(
            "Input pointcloud is not a valid float32 pointcloud file."
        )
    points = np.frombuffer(raw, dtype="<f4").reshape((-1, dimension)).astype(
        np.float32,
        copy=True,
    )
    _validate_points(points)
    return points, required_text(binding.get("bin_source_format"), "bin_source_format")


def _read_ascii_pcd(
    source_path: Path,
    binding: Dict[str, Any],
) -> tuple[np.ndarray, str]:
    encoding = required_text(binding.get("pcd_encoding"), "pcd_encoding")
    required_fields = [
        field.lower()
        for field in required_text_list(
            binding.get("pcd_required_fields"),
            "pcd_required_fields",
        )
    ]
    supported_data_modes = {
        mode.lower()
        for mode in required_text_list(
            binding.get("pcd_supported_data_modes"),
            "pcd_supported_data_modes",
        )
    }
    try:
        lines = source_path.read_text(encoding=encoding).splitlines()
    except UnicodeError as exc:
        raise AssetValidationError(
            "Input PCD pointcloud could not be decoded."
        ) from exc

    fields: list[str] = []
    expected_points: int | None = None
    data_mode: str | None = None
    data_start_index: int | None = None
    for index, line in enumerate(lines):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        parts = stripped.split()
        key = parts[0].lower()
        values = parts[1:]
        if key == "fields":
            fields = [value.lower() for value in values]
        elif key == "points" and values:
            try:
                expected_points = int(values[0])
            except ValueError as exc:
                raise AssetValidationError(
                    "Input PCD pointcloud has an invalid POINTS header."
                ) from exc
        elif key == "data" and values:
            data_mode = values[0].lower()
            data_start_index = index + 1
            break

    if not fields or data_mode is None or data_start_index is None:
        raise AssetValidationError(
            "Input PCD pointcloud is not a valid ASCII PCD file."
        )
    if data_mode not in supported_data_modes:
        raise AssetValidationError(
            f"Input PCD pointcloud data mode '{data_mode}' is not supported."
        )

    field_indices: list[int] = []
    for field in required_fields:
        if field not in fields:
            raise AssetValidationError(
                f"Input PCD pointcloud is missing required field '{field}'."
            )
        field_indices.append(fields.index(field))

    rows: list[list[float]] = []
    for line in lines[data_start_index:]:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        parts = stripped.split()
        if len(parts) < len(fields):
            raise AssetValidationError(
                "Input PCD pointcloud is not a valid ASCII PCD file."
            )
        try:
            rows.append([float(parts[index]) for index in field_indices])
        except ValueError as exc:
            raise AssetValidationError(
                "Input PCD pointcloud is not a valid ASCII PCD file."
            ) from exc

    if expected_points is not None and expected_points != len(rows):
        raise AssetValidationError(
            "Input PCD pointcloud point count does not match its header."
        )
    points = np.asarray(rows, dtype=np.float32)
    if points.size == 0:
        points = np.empty((0, len(required_fields)), dtype=np.float32)
    _validate_points(points)
    return points, required_text(
        binding.get("pcd_ascii_source_format"),
        "pcd_ascii_source_format",
    )


def _validate_points(points: np.ndarray) -> None:
    if points.ndim != 2 or points.shape[1] < 3:
        raise AssetValidationError(
            "Input pointcloud is not a valid float32 pointcloud file."
        )
    if points.size and not np.isfinite(points).all():
        raise AssetValidationError(
            "Input pointcloud contains non-finite coordinate values."
        )


def _parameter_range(
    parameters: Dict[str, Any],
    axis: str,
) -> tuple[float, float]:
    minimum = _required_float(parameters.get(f"{axis}_min"), f"{axis}_min")
    maximum = _required_float(parameters.get(f"{axis}_max"), f"{axis}_max")
    if minimum > maximum:
        raise AssetValidationError(
            f"{axis}_min must be less than or equal to {axis}_max."
        )
    return minimum, maximum


def _passthrough_filter(
    points: np.ndarray,
    *,
    x_range: tuple[float, float],
    y_range: tuple[float, float],
    z_range: tuple[float, float],
) -> np.ndarray:
    if len(points) == 0:
        return points.copy()
    mask = (
        (points[:, 0] >= x_range[0])
        & (points[:, 0] <= x_range[1])
        & (points[:, 1] >= y_range[0])
        & (points[:, 1] <= y_range[1])
        & (points[:, 2] >= z_range[0])
        & (points[:, 2] <= z_range[1])
    )
    return points[mask]


def _voxel_downsample(points: np.ndarray, voxel_size: float) -> np.ndarray:
    if len(points) == 0:
        return points.copy()
    xyz = points[:, :3]
    minimum = xyz.min(axis=0)
    voxel_coords = np.floor((xyz - minimum) / voxel_size).astype(np.int64)
    _unique_coords, inverse, counts = np.unique(
        voxel_coords,
        axis=0,
        return_inverse=True,
        return_counts=True,
    )
    sums = np.zeros((len(counts), points.shape[1]), dtype=np.float64)
    np.add.at(sums, inverse, points.astype(np.float64, copy=False))
    return (sums / counts[:, np.newaxis]).astype(np.float32)


def _axis_bounds(points: np.ndarray) -> Dict[str, list[float]]:
    if len(points) == 0:
        return {"x": [], "y": [], "z": []}
    return {
        "x": [float(points[:, 0].min()), float(points[:, 0].max())],
        "y": [float(points[:, 1].min()), float(points[:, 1].max())],
        "z": [float(points[:, 2].min()), float(points[:, 2].max())],
    }


def _point_reduction_ratio(
    input_point_count: int,
    output_point_count: int,
) -> float:
    if input_point_count <= 0:
        return 0.0
    return round(1.0 - (output_point_count / input_point_count), 8)


def _positive_float(value: Any, label: str) -> float:
    resolved = _required_float(value, label)
    if resolved <= 0.0:
        raise AssetValidationError(f"{label} must be positive.")
    return resolved


def _required_float(value: Any, label: str) -> float:
    if value is None:
        raise AssetValidationError(f"{label} is required.")
    try:
        return float(value)
    except (TypeError, ValueError) as exc:
        raise AssetValidationError(f"{label} must be a number.") from exc
