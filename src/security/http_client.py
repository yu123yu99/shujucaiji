from urllib.parse import urljoin

import requests

from src.config.config_manager import ConfigManager
from src.security.url_policy import OutboundURLPolicy


_REDIRECT_STATUSES = {301, 302, 303, 307, 308}


def close_response(response) -> None:
    close = getattr(response, "close", None)
    if close:
        close()


class SafeHttpClient:
    def __init__(self, config: ConfigManager):
        self._policy = OutboundURLPolicy(config)
        self._max_redirects = int(config.get("crawler.security.max_redirects"))

    def get(self, url: str, **kwargs):
        current_url = url
        for redirect_count in range(self._max_redirects + 1):
            self._policy.validate(current_url)
            response = requests.get(
                current_url,
                allow_redirects=False,
                **kwargs,
            )
            location = getattr(response, "headers", {}).get("Location")
            if response.status_code not in _REDIRECT_STATUSES or not location:
                return response

            close_response(response)
            if redirect_count >= self._max_redirects:
                raise ValueError("Crawler response exceeded the configured redirect limit.")
            current_url = urljoin(current_url, location)

        raise ValueError("Crawler response exceeded the configured redirect limit.")


def iter_content_limited(response, *, chunk_size: int, max_bytes: int):
    content_length = getattr(response, "headers", {}).get("Content-Length")
    if content_length:
        try:
            if int(content_length) > max_bytes:
                close_response(response)
                raise ValueError("Crawler response exceeds the configured size limit.")
        except ValueError as exc:
            if "size limit" in str(exc):
                raise

    total = 0
    for chunk in response.iter_content(chunk_size=chunk_size):
        if not chunk:
            continue
        total += len(chunk)
        if total > max_bytes:
            close_response(response)
            raise ValueError("Crawler response exceeds the configured size limit.")
        yield chunk


def read_text_limited(response, *, chunk_size: int, max_bytes: int) -> str:
    payload = b"".join(
        iter_content_limited(
            response,
            chunk_size=chunk_size,
            max_bytes=max_bytes,
        )
    )
    if not payload and getattr(response, "text", ""):
        payload = str(response.text).encode(getattr(response, "encoding", None) or "utf-8")
        if len(payload) > max_bytes:
            close_response(response)
            raise ValueError("Crawler response exceeds the configured size limit.")
    encoding = getattr(response, "encoding", None) or "utf-8"
    return payload.decode(encoding, errors="replace")
