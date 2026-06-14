from typing import Iterable, Optional
from urllib.parse import urljoin, urlparse


def to_http_url(base_url: str, candidate: Optional[str]) -> Optional[str]:
    if not candidate:
        return None
    full_url = urljoin(base_url, str(candidate).strip())
    parsed = urlparse(full_url)
    if parsed.scheme in ("http", "https") and parsed.netloc:
        return full_url
    return None


def parse_srcset(value: Optional[str]) -> list[str]:
    if not value:
        return []
    urls = []
    for candidate in str(value).split(","):
        parts = candidate.strip().split()
        if parts:
            urls.append(parts[0])
    return urls


def collect_attr_urls(base_url: str, tag, attrs: Iterable[str]) -> list[str]:
    urls = []
    for attr in attrs:
        url = to_http_url(base_url, tag.get(attr))
        if url:
            urls.append(url)
    return urls


def collect_srcset_urls(base_url: str, tag, attrs: Iterable[str]) -> list[str]:
    urls = []
    for attr in attrs:
        for candidate in parse_srcset(tag.get(attr)):
            url = to_http_url(base_url, candidate)
            if url:
                urls.append(url)
    return urls


def unique_preserving_order(urls: Iterable[str]) -> list[str]:
    seen = set()
    result = []
    for url in urls:
        if url not in seen:
            seen.add(url)
            result.append(url)
    return result


def filter_urls_by_extensions(urls: Iterable[str], allowed_extensions: Iterable[str]) -> list[str]:
    allowed = {str(ext).lower() for ext in allowed_extensions}
    matched = []
    for url in urls:
        parsed = urlparse(str(url))
        if not parsed.scheme in {"http", "https"}:
            continue
        path = parsed.path.lower()
        if any(path.endswith(ext) for ext in allowed):
            matched.append(str(url))
    return unique_preserving_order(matched)
