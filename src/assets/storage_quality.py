from __future__ import annotations

import os
from copy import deepcopy
from typing import Any, Dict, Iterable, Optional
from urllib.parse import unquote, urlparse
from urllib.request import url2pathname


EXTERNAL_URI_SCHEMES = {
    "http",
    "https",
    "s3",
    "gs",
    "az",
    "minio",
    "postgres",
    "redis",
}


def with_storage_quality(asset: Dict[str, Any]) -> Dict[str, Any]:
    enriched = deepcopy(asset)
    quality = evaluate_storage_quality(
        enriched.get("uri"),
        metadata=enriched.get("metadata"),
    )
    enriched.update(quality)
    return enriched


def evaluate_storage_quality(
    uri: Any,
    *,
    metadata: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    metadata = metadata or {}
    local_path = resolve_local_path(uri)
    if local_path is None:
        return {
            "storage_state": "external" if str(uri or "").strip() else "unknown",
            "quality_flags": [],
        }

    explicit_available = metadata.get("file_available")
    if isinstance(explicit_available, bool):
        available = explicit_available
    else:
        available = os.path.exists(local_path)

    return {
        "storage_state": "available" if available else "missing",
        "quality_flags": [] if available else ["missing_file"],
    }


def summarize_storage_quality(items: Iterable[Dict[str, Any]]) -> Dict[str, Any]:
    distribution: Dict[str, int] = {}
    missing_file_count = 0
    file_backed_asset_count = 0

    for item in items:
        state = str(item.get("storage_state") or "unknown")
        distribution[state] = distribution.get(state, 0) + 1
        if state in {"available", "missing"}:
            file_backed_asset_count += 1
        if state == "missing":
            missing_file_count += 1

    return {
        "storage_state_distribution": dict(sorted(distribution.items())),
        "missing_file_count": missing_file_count,
        "file_backed_asset_count": file_backed_asset_count,
        "data_quality_status": resolve_data_quality_status(
            total_count=sum(distribution.values()),
            missing_file_count=missing_file_count,
        ),
    }


def resolve_data_quality_status(*, total_count: int, missing_file_count: int) -> str:
    if total_count <= 0:
        return "empty"
    if missing_file_count > 0:
        return "attention"
    return "ready"


def merge_storage_quality_summaries(*summaries: Dict[str, Any]) -> Dict[str, Any]:
    distribution: Dict[str, int] = {}
    missing_file_count = 0
    file_backed_asset_count = 0

    for summary in summaries:
        for state, count in (summary.get("storage_state_distribution") or {}).items():
            distribution[str(state)] = distribution.get(str(state), 0) + int(count or 0)
        missing_file_count += int(summary.get("missing_file_count") or 0)
        file_backed_asset_count += int(summary.get("file_backed_asset_count") or 0)

    return {
        "storage_state_distribution": dict(sorted(distribution.items())),
        "missing_file_count": missing_file_count,
        "file_backed_asset_count": file_backed_asset_count,
        "data_quality_status": resolve_data_quality_status(
            total_count=sum(distribution.values()),
            missing_file_count=missing_file_count,
        ),
    }


def resolve_local_path(uri: Any) -> Optional[str]:
    text = str(uri or "").strip()
    if not text:
        return None

    # urlparse treats Windows drive letters (for example ``D:\data``) as URI
    # schemes, so recognize absolute filesystem paths before URI dispatch.
    if os.path.isabs(text):
        return text

    parsed = urlparse(text)
    scheme = parsed.scheme.lower()
    if scheme == "file":
        path = url2pathname(unquote(parsed.path or ""))
        if os.name == "nt" and path.startswith("/") and len(path) > 2 and path[2] == ":":
            path = path[1:]
        if parsed.netloc:
            path = f"//{parsed.netloc}{path}"
        return path

    if scheme and scheme in EXTERNAL_URI_SCHEMES:
        return None
    if scheme and scheme not in EXTERNAL_URI_SCHEMES:
        return None

    if text.startswith("."):
        return text
    if os.path.sep in text:
        return text
    if os.altsep and os.altsep in text:
        return text
    return None
