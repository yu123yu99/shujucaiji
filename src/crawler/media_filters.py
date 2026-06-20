from __future__ import annotations

from collections.abc import Iterable
from urllib.parse import urlparse

from src.crawler.media_url_extractor import unique_preserving_order


def _normalized_list(values) -> list[str]:
    if not isinstance(values, list):
        return []
    normalized = []
    for value in values:
        item = str(value or "").strip().lower()
        if item:
            normalized.append(item)
    return unique_preserving_order(normalized)


def normalize_media_filters(filters) -> dict:
    if not isinstance(filters, dict):
        return {}
    return {
        "include_hosts": _normalized_list(filters.get("include_hosts")),
        "exclude_hosts": _normalized_list(filters.get("exclude_hosts")),
        "include_path_keywords": _normalized_list(filters.get("include_path_keywords")),
        "exclude_path_keywords": _normalized_list(filters.get("exclude_path_keywords")),
        "extensions": [
            ext if ext.startswith(".") else f".{ext}"
            for ext in _normalized_list(filters.get("extensions"))
        ],
    }


def _host_matches(hostname: str, domain: str) -> bool:
    return hostname == domain or hostname.endswith(f".{domain}")


def _url_allowed(media_url: str, filters: dict) -> bool:
    parsed = urlparse(str(media_url))
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return False

    hostname = (parsed.hostname or "").lower().rstrip(".")
    path = (parsed.path or "").lower()
    include_hosts = filters.get("include_hosts") or []
    exclude_hosts = filters.get("exclude_hosts") or []
    include_keywords = filters.get("include_path_keywords") or []
    exclude_keywords = filters.get("exclude_path_keywords") or []
    extensions = filters.get("extensions") or []

    if include_hosts and not any(_host_matches(hostname, host) for host in include_hosts):
        return False
    if exclude_hosts and any(_host_matches(hostname, host) for host in exclude_hosts):
        return False
    if extensions and not any(path.endswith(ext) for ext in extensions):
        return False
    if include_keywords and not any(keyword in path for keyword in include_keywords):
        return False
    if exclude_keywords and any(keyword in path for keyword in exclude_keywords):
        return False
    return True


def filter_media_urls(urls: Iterable[str], filters) -> list[str]:
    normalized_filters = normalize_media_filters(filters)
    if not normalized_filters:
        return unique_preserving_order(urls)
    return [
        media_url
        for media_url in unique_preserving_order(urls)
        if _url_allowed(media_url, normalized_filters)
    ]
