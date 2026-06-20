from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Optional, Protocol


@dataclass(frozen=True)
class LocalProcessingOutput:
    name: str
    uri: str
    modality: str
    mime_type: Optional[str] = None
    checksum: Optional[str] = None
    size_bytes: Optional[int] = None
    metadata: Dict[str, Any] = field(default_factory=dict)
    metrics: Dict[str, Any] = field(default_factory=dict)


LocalProcessingResult = LocalProcessingOutput | list[LocalProcessingOutput]


class LocalExecutor(Protocol):
    def execute(
        self,
        *,
        asset: Dict[str, Any],
        job: Dict[str, Any],
        binding: Dict[str, Any],
        output_dir: Path,
    ) -> LocalProcessingResult:
        ...
