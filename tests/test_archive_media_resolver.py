import json

import requests

from src.crawler.archive_media_resolver import ArchiveMediaResolver


class ResolverConfig:
    def __init__(self, values=None):
        self.values = {
            "crawler.archive.metadata_enabled": True,
            "crawler.archive.allowed_hosts": ["archive.org"],
            "crawler.archive.details_path_prefix": "/details/",
            "crawler.archive.metadata_url_template": "https://archive.org/metadata/{identifier}",
            "crawler.archive.download_url_template": "https://archive.org/download/{identifier}/{filename}",
            "crawler.archive.allowed_video_extensions": [".mp4", ".ogv", ".webm"],
            "crawler.archive.prefer_smallest_video": True,
            "crawler.archive.max_candidate_files": 2,
            "crawler.security.max_html_bytes": 1024 * 1024,
            "crawler.security.max_video_bytes": 4000,
            "crawler.download_chunk_size": 1024,
        }
        self.values.update(values or {})

    def get(self, key, default=None):
        return self.values.get(key, default)


class FakeResponse:
    status_code = 200
    encoding = "utf-8"
    headers = {}

    def __init__(self, payload):
        self.payload = json.dumps(payload).encode("utf-8")

    def iter_content(self, chunk_size):
        yield self.payload

    def close(self):
        return None


class FakeHttpClient:
    def __init__(self, payload):
        self.payload = payload
        self.requested_urls = []

    def get(self, url, **_kwargs):
        self.requested_urls.append(url)
        return FakeResponse(self.payload)


def test_archive_resolver_selects_small_public_video_and_encodes_filename():
    client = FakeHttpClient(
        {
            "metadata": {"identifier": "public-item"},
            "files": [
                {"name": "large.mp4", "size": "5000"},
                {"name": "small file.mp4", "size": "1000"},
                {"name": "preview.webm", "size": "2000"},
                {"name": "cover.jpg", "size": "300"},
            ],
        }
    )
    resolver = ArchiveMediaResolver(ResolverConfig(), http_client=client)

    result = resolver.resolve("https://archive.org/details/public-item")

    assert client.requested_urls == ["https://archive.org/metadata/public-item"]
    assert result.attempted is True
    assert result.error is None
    assert result.candidates == [
        "https://archive.org/download/public-item/small%20file.mp4",
        "https://archive.org/download/public-item/preview.webm",
    ]
    assert result.skipped_oversize_count == 1


def test_archive_resolver_does_not_request_unmatched_hosts():
    client = FakeHttpClient({"files": []})
    resolver = ArchiveMediaResolver(ResolverConfig(), http_client=client)

    result = resolver.resolve("https://example.com/details/public-item")

    assert result.attempted is False
    assert result.candidates == []
    assert client.requested_urls == []


def test_archive_resolver_returns_error_when_metadata_request_times_out():
    class TimeoutHttpClient:
        def get(self, _url, **_kwargs):
            raise requests.Timeout("metadata request timed out")

    resolver = ArchiveMediaResolver(
        ResolverConfig(),
        http_client=TimeoutHttpClient(),
    )

    result = resolver.resolve("https://archive.org/details/public-item")

    assert result.attempted is True
    assert result.candidates == []
    assert result.error == "metadata request timed out"
