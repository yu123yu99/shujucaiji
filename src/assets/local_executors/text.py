from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any, Dict

from src.assets.catalog import AssetValidationError
from src.assets.local_executors.common import (
    build_output_path,
    optional_text,
    positive_int,
    required_text,
    resolve_local_input_path,
)
from src.assets.local_executors.contracts import LocalProcessingOutput


class TextNormalizeExecutor:
    def execute(
        self,
        *,
        asset: Dict[str, Any],
        job: Dict[str, Any],
        binding: Dict[str, Any],
        output_dir: Path,
    ) -> LocalProcessingOutput:
        source_path = resolve_local_input_path(asset.get("uri"))
        input_bytes = source_path.read_bytes()
        max_input_bytes = positive_int(
            binding.get("max_input_bytes"),
            "max_input_bytes",
        )
        if len(input_bytes) > max_input_bytes:
            raise AssetValidationError(
                "Input text exceeds local executor size limit."
            )

        encoding = required_text(binding.get("encoding"), "text encoding")
        read_errors = required_text(binding.get("read_errors"), "text read_errors")
        text = input_bytes.decode(encoding, errors=read_errors)
        parameters = job.get("parameters") or {}
        normalized = text.replace("\r\n", "\n").replace("\r", "\n")
        if bool(parameters.get("trim_trailing_whitespace")):
            normalized = "\n".join(line.rstrip() for line in normalized.split("\n"))
        if bool(parameters.get("collapse_blank_lines")):
            normalized = "\n".join(
                line
                for line in normalized.split("\n")
                if line.strip()
            )
        if bool(binding.get("ensure_trailing_newline")) and not normalized.endswith("\n"):
            normalized = f"{normalized}\n"

        output_path = build_output_path(
            source_path=source_path,
            job=job,
            binding=binding,
            output_dir=output_dir,
        )
        output_path.write_text(normalized, encoding=encoding)
        output_bytes = output_path.read_bytes()
        checksum = hashlib.sha256(output_bytes).hexdigest()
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
                },
            },
            metrics={
                "input_size_bytes": len(input_bytes),
                "output_size_bytes": len(output_bytes),
                "line_count": len(normalized.splitlines()),
            },
        )
