from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Optional
from urllib.parse import unquote, urlparse

from src.assets.catalog import (
    AssetNotFoundError,
    AssetValidationError,
)


def resolve_local_input_path(uri: Any) -> Path:
    text = str(uri or "").strip()
    if not text:
        raise AssetValidationError("Local processing source asset uri is required.")
    if text.lower().startswith("file://"):
        parsed = urlparse(text)
        path_text = unquote(parsed.path)
        if parsed.netloc:
            path_text = f"//{parsed.netloc}{path_text}"
        path = Path(path_text)
    else:
        path = Path(text)
    resolved = path.resolve()
    if not resolved.exists() or not resolved.is_file():
        raise AssetNotFoundError(
            f"Local processing source file '{resolved}' was not found."
        )
    return resolved


def build_output_path(
    *,
    source_path: Path,
    job: dict[str, Any],
    binding: dict[str, Any],
    output_dir: Path,
    extra_values: Optional[dict[str, Any]] = None,
) -> Path:
    extension = required_text(binding.get("output_extension"), "output_extension")
    template = required_text(
        binding.get("output_filename_template"),
        "output_filename_template",
    )
    values = {
        "source_stem": safe_filename_part(source_path.stem),
        "suffix": safe_filename_part(binding.get("output_name_suffix")),
        "job_id": safe_filename_part(job.get("job_id")),
        "extension": extension if extension.startswith(".") else f".{extension}",
    }
    if extra_values:
        values.update({
            str(key): safe_filename_part(value)
            for key, value in extra_values.items()
        })
    output_name = template.format(**values)
    resolved = (output_dir / output_name).resolve()
    if not resolved.is_relative_to(output_dir.resolve()):
        raise AssetValidationError("Local processing output path escapes output_dir.")
    return resolved


def safe_filename_part(value: Any) -> str:
    text = str(value or "").strip()
    sanitized = re.sub(r"[^A-Za-z0-9._-]+", "_", text)
    return sanitized.strip("._-") or "asset"


def positive_int(value: Any, label: str) -> int:
    resolved = int(value)
    if resolved <= 0:
        raise AssetValidationError(f"{label} must be positive.")
    return resolved


def required_bool(value: Any, label: str) -> bool:
    if not isinstance(value, bool):
        raise AssetValidationError(f"{label} must be a boolean.")
    return value


def required_csv_char(value: Any, label: str) -> str:
    text = required_text(value, label)
    if len(text) != 1:
        raise AssetValidationError(f"{label} must be a single character.")
    return text


def required_raw_text(value: Any, label: str) -> str:
    text = str(value) if value is not None else ""
    if not text:
        raise AssetValidationError(f"{label} is required.")
    return text


def required_text_list(value: Any, label: str) -> list[str]:
    if not isinstance(value, list):
        raise AssetValidationError(f"{label} must be a list.")
    resolved = [str(item).strip() for item in value if str(item).strip()]
    if not resolved:
        raise AssetValidationError(f"{label} must not be empty.")
    return resolved


def normalize_extension_list(values: list[str]) -> set[str]:
    normalized = set()
    for value in values:
        text = value.strip().lower()
        normalized.add(text if text.startswith(".") else f".{text}")
    return normalized


def required_text(value: Any, label: str) -> str:
    text = str(value or "").strip()
    if not text:
        raise AssetValidationError(f"{label} is required.")
    return text


def optional_text(value: Any) -> Optional[str]:
    text = str(value).strip() if value is not None else ""
    return text or None
