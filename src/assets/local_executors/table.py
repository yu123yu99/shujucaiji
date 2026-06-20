from __future__ import annotations

import csv
import hashlib
import io
from pathlib import Path
from typing import Any, Dict

from src.assets.catalog import AssetValidationError
from src.assets.local_executors.common import (
    build_output_path,
    optional_text,
    positive_int,
    required_bool,
    required_csv_char,
    required_raw_text,
    required_text,
    resolve_local_input_path,
)
from src.assets.local_executors.contracts import LocalProcessingOutput


class TableNormalizeExecutor:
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
                "Input table exceeds local executor size limit."
            )

        encoding = required_text(binding.get("encoding"), "table encoding")
        read_errors = required_text(binding.get("read_errors"), "table read_errors")
        input_delimiter = required_csv_char(
            binding.get("input_delimiter"),
            "input_delimiter",
        )
        output_delimiter = required_csv_char(
            binding.get("output_delimiter"),
            "output_delimiter",
        )
        quotechar = required_csv_char(binding.get("quotechar"), "quotechar")
        output_lineterminator = required_raw_text(
            binding.get("output_lineterminator"),
            "output_lineterminator",
        )
        trim_headers = required_bool(binding.get("trim_headers"), "trim_headers")
        trim_cells = required_bool(binding.get("trim_cells"), "trim_cells")
        drop_empty_rows = required_bool(
            binding.get("drop_empty_rows"),
            "drop_empty_rows",
        )
        ensure_trailing_newline = required_bool(
            binding.get("ensure_trailing_newline"),
            "ensure_trailing_newline",
        )

        text = input_bytes.decode(encoding, errors=read_errors)
        rows, dropped_empty_rows = _normalize_table_rows(
            text,
            input_delimiter=input_delimiter,
            quotechar=quotechar,
            trim_headers=trim_headers,
            trim_cells=trim_cells,
            drop_empty_rows=drop_empty_rows,
        )
        output_text = _serialize_table_rows(
            rows,
            output_delimiter=output_delimiter,
            quotechar=quotechar,
            lineterminator=output_lineterminator,
        )
        if ensure_trailing_newline and output_text and not output_text.endswith(
            output_lineterminator
        ):
            output_text = f"{output_text}{output_lineterminator}"

        output_path = build_output_path(
            source_path=source_path,
            job=job,
            binding=binding,
            output_dir=output_dir,
        )
        output_bytes = output_text.encode(encoding)
        output_path.write_bytes(output_bytes)
        checksum = hashlib.sha256(output_bytes).hexdigest()
        metadata_key = required_text(binding.get("metadata_key"), "metadata_key")
        column_count = len(rows[0]) if rows else 0
        row_count = max(len(rows) - 1, 0)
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
                "row_count": row_count,
                "column_count": column_count,
                "dropped_empty_row_count": dropped_empty_rows,
            },
        )


def _normalize_table_rows(
    text: str,
    *,
    input_delimiter: str,
    quotechar: str,
    trim_headers: bool,
    trim_cells: bool,
    drop_empty_rows: bool,
) -> tuple[list[list[str]], int]:
    reader = csv.reader(
        io.StringIO(text),
        delimiter=input_delimiter,
        quotechar=quotechar,
    )
    rows: list[list[str]] = []
    dropped_empty_rows = 0
    header_seen = False
    for row in reader:
        should_trim = trim_headers if not header_seen else trim_cells
        normalized_row = [
            str(cell).strip() if should_trim else str(cell)
            for cell in row
        ]
        if drop_empty_rows and all(not cell.strip() for cell in normalized_row):
            dropped_empty_rows += 1
            continue
        rows.append(normalized_row)
        header_seen = True
    return rows, dropped_empty_rows


def _serialize_table_rows(
    rows: list[list[str]],
    *,
    output_delimiter: str,
    quotechar: str,
    lineterminator: str,
) -> str:
    output = io.StringIO()
    writer = csv.writer(
        output,
        delimiter=output_delimiter,
        quotechar=quotechar,
        lineterminator=lineterminator,
    )
    writer.writerows(rows)
    return output.getvalue()
