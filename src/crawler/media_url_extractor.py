import json
import re
from typing import Iterable, Optional
from urllib.parse import urljoin, urlparse

CSS_URL_PATTERN = re.compile(r"url\(\s*(['\"]?)(.*?)\1\s*\)", re.IGNORECASE)
TEXT_URL_PATTERN = re.compile(r"https?://[^\s\"'<>]+", re.IGNORECASE)
EMBEDDED_MEDIA_STRING_PATTERN = re.compile(
    r"""(?P<quote>["'])(?P<url>(?:https?://|//|/|\./|\../)[^"']+?)(?P=quote)"""
)

IMAGE_STRUCTURED_KEYS = {"contenturl", "thumbnailurl", "image"}
VIDEO_STRUCTURED_KEYS = {"contenturl", "videourl", "video", "hls", "hlsurl", "stream", "streamurl"}
NESTED_URL_KEYS = {"url", "@id", "contenturl", "thumbnailurl"}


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


def parse_css_url_values(value: Optional[str]) -> list[str]:
    if not value:
        return []
    return [
        match.group(2).strip()
        for match in CSS_URL_PATTERN.finditer(str(value))
        if match.group(2).strip()
    ]


def collect_css_urls(base_url: str, tag, attrs: Iterable[str]) -> list[str]:
    urls = []
    for attr in attrs:
        value = tag.get(attr)
        if not value:
            continue
        candidates = parse_css_url_values(value)
        if not candidates and attr != "style":
            candidates = [str(value)]
        for candidate in candidates:
            url = to_http_url(base_url, candidate)
            if url:
                urls.append(url)
    return urls


def collect_text_urls(base_url: str, text: Optional[str]) -> list[str]:
    urls = []
    for candidate in TEXT_URL_PATTERN.findall(str(text or "")):
        url = to_http_url(base_url, candidate.rstrip("),;]'\""))
        if url:
            urls.append(url)
    return urls


def _has_allowed_extension(url: str, allowed_extensions: Iterable[str]) -> bool:
    allowed = {str(ext).lower() for ext in allowed_extensions}
    path = urlparse(str(url)).path.lower()
    return any(path.endswith(ext) for ext in allowed)


def collect_embedded_media_urls(
    base_url: str,
    text: Optional[str],
    allowed_extensions: Iterable[str],
) -> list[str]:
    if not text:
        return []
    candidates = []
    for candidate in TEXT_URL_PATTERN.findall(str(text)):
        candidates.append(candidate.rstrip("),;]'\""))
    for match in EMBEDDED_MEDIA_STRING_PATTERN.finditer(str(text)):
        candidates.append(match.group("url").strip().rstrip(".)},]\\"))

    urls = []
    for candidate in candidates:
        url = to_http_url(base_url, candidate)
        if not url:
            continue
        if not _has_allowed_extension(url, allowed_extensions):
            continue
        urls.append(url)
    return unique_preserving_order(urls)


def _extract_urls_from_structured_value(base_url: str, value) -> list[str]:
    urls = []
    if isinstance(value, str):
        url = to_http_url(base_url, value)
        if url:
            urls.append(url)
    elif isinstance(value, list):
        for item in value:
            urls.extend(_extract_urls_from_structured_value(base_url, item))
    elif isinstance(value, dict):
        for key, nested_value in value.items():
            if str(key).lower() in NESTED_URL_KEYS:
                urls.extend(_extract_urls_from_structured_value(base_url, nested_value))
            elif isinstance(nested_value, (list, dict)):
                urls.extend(_extract_urls_from_structured_value(base_url, nested_value))
    return urls


def _collect_structured_node_urls(base_url: str, node, accepted_keys: set[str]) -> list[str]:
    urls = []
    if isinstance(node, list):
        for item in node:
            urls.extend(_collect_structured_node_urls(base_url, item, accepted_keys))
    elif isinstance(node, dict):
        for key, value in node.items():
            key_name = str(key).lower()
            if key_name in accepted_keys:
                urls.extend(_extract_urls_from_structured_value(base_url, value))
            if isinstance(value, (list, dict)):
                urls.extend(_collect_structured_node_urls(base_url, value, accepted_keys))
    return urls


def collect_structured_media_urls(base_url: str, soup, media_type: str) -> list[str]:
    accepted_keys = IMAGE_STRUCTURED_KEYS if media_type == "image" else VIDEO_STRUCTURED_KEYS
    urls = []
    for script in soup.find_all("script"):
        script_type = (script.get("type") or "").lower()
        if "ld+json" not in script_type:
            continue
        text = script.string or script.get_text("", strip=True)
        if not text:
            continue
        try:
            payload = json.loads(text)
        except (TypeError, ValueError):
            continue
        urls.extend(_collect_structured_node_urls(base_url, payload, accepted_keys))
    return unique_preserving_order(urls)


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
