from datetime import datetime, timezone

import requests

from src.crawler.archive_media_resolver import ArchiveResolution
from src.crawler.browser_embedded_media import EmbeddedImageSaveResult
from src.crawler.browser_renderer import BrowserRendererFailed
from src.crawler.image_crawler import GeneralImageCrawler
from src.crawler.video_crawler import GeneralVideoCrawler
from src.crawler.video_acquisition import (
    ResolvedMediaStream,
    VideoAcquisitionExecutionResult,
    VideoAcquisitionPlan,
    VideoResolutionResult,
)


class DummyConfig:
    def __init__(self):
        self.values = {
            "crawler.headers": {},
            "crawler.timeout_seconds": 1,
            "crawler.delay_seconds": 0,
            "crawler.max_retries": 1,
            "crawler.retry_backoff_factor": 1,
            "crawler.retry_initial_delay": 0,
            "crawler.security.max_html_bytes": 1024 * 1024,
            "crawler.security.max_image_bytes": 1024 * 1024,
            "crawler.security.max_video_bytes": 1024 * 1024,
            "crawler.security.max_redirects": 3,
            "crawler.security.allow_private_networks": False,
            "crawler.security.allowed_ports": [80, 443],
            "crawler.allowed_image_extensions": [".jpg", ".jpeg", ".png", ".webp", ".bmp"],
            "crawler.allowed_video_extensions": [".mp4", ".webm", ".avi", ".mov", ".mkv", ".ogg", ".m3u8", ".mpd"],
            "crawler.ua_pool": [],
            "crawler.proxies": [],
            "crawler.browser_fallback.enabled": False,
            "crawler.browser_fallback.timeout_ms": 5000,
            "crawler.browser_fallback.wait_until": "networkidle",
            "crawler.browser_fallback.scroll_steps": 2,
            "crawler.browser_fallback.scroll_pause_ms": 100,
            "crawler.browser_fallback.max_candidate_attempts": 12,
            "crawler.content_hash_dedup.enabled": False,
            "crawler.content_hash_dedup.chunk_size_bytes": 1024,
            "crawler.content_hash_index_path": "",
            "crawler.send_media_referer": True,
            "crawler.pagination.enabled": False,
            "crawler.pagination.max_pages": 3,
            "crawler.pagination.max_allowed_pages": 10,
        }

    def get(self, key, default=None):
        return self.values.get(key, default)


class EmptyCrawlerDB:
    bk_tree = None

    def __init__(self, _config):
        pass

    def get_all_video_tasks(self):
        return []


def test_project_config_initializes_video_crawler_without_optional_hash_index():
    from src.config.config_manager import ConfigManager

    config = ConfigManager("config.yaml")
    crawler = GeneralVideoCrawler(config)

    assert crawler.content_hash_index.enabled is False
    assert crawler.content_hash_index.chunk_size > 0
    assert crawler.max_html_bytes == 12 * 1024 * 1024


class AllowAllRobots:
    def evaluate(self, _url):
        return {"allowed": True}


def _enable_request_credentials(config):
    config.values.update(
        {
            "crawler.request_headers": {
                "Authorization": "Bearer media-secret",
            },
            "crawler.request_cookies": [
                {
                    "name": "session",
                    "value": "cookie-secret",
                    "domain": "cdn.example.test",
                }
            ],
            "crawler.request_credential_allowed_domains": [
                "cdn.example.test",
            ],
        }
    )


def test_image_download_sends_scoped_credentials_to_media_request(
    tmp_path,
    monkeypatch,
):
    import src.db.db_manager as db_manager_module

    config = DummyConfig()
    _enable_request_credentials(config)
    crawler = GeneralImageCrawler(config)
    crawler._check_image_quality = lambda _path: True
    monkeypatch.setattr(db_manager_module, "DBManager", EmptyCrawlerDB)
    captured_headers = {}

    class FakeResponse:
        status_code = 200
        headers = {"content-length": "15"}

        def iter_content(self, chunk_size):
            del chunk_size
            yield b"image payload"

        def close(self):
            return None

    def fake_get(_url, **kwargs):
        captured_headers.update(kwargs["headers"])
        return FakeResponse()

    crawler.http_client.get = fake_get

    saved_path = crawler._download_image(
        "https://cdn.example.test/protected.jpg",
        str(tmp_path),
        source_page_url="https://cdn.example.test/gallery?token=hidden#preview",
    )

    assert saved_path
    assert captured_headers["Authorization"] == "Bearer media-secret"
    assert captured_headers["Cookie"] == "session=cookie-secret"
    assert captured_headers["Referer"] == "https://cdn.example.test/gallery"


def test_image_download_records_size_limit_failure(tmp_path, monkeypatch):
    import src.db.db_manager as db_manager_module

    config = DummyConfig()
    config.values["crawler.security.max_image_bytes"] = 4
    crawler = GeneralImageCrawler(config)
    monkeypatch.setattr(db_manager_module, "DBManager", EmptyCrawlerDB)

    class OversizeResponse:
        status_code = 200
        headers = {"Content-Length": "10"}

        def iter_content(self, chunk_size):
            del chunk_size
            yield b"0123456789"

        def close(self):
            return None

    crawler.http_client.get = lambda _url, **_kwargs: OversizeResponse()

    saved_path = crawler._download_image(
        "https://cdn.example.test/oversize.jpg",
        str(tmp_path),
    )

    assert saved_path == ""
    assert crawler.failure_tracker.build(status="empty")["reason_code"] == "size_limit"


def test_image_download_records_forbidden_media_response(tmp_path, monkeypatch):
    import src.db.db_manager as db_manager_module

    crawler = GeneralImageCrawler(DummyConfig())
    monkeypatch.setattr(db_manager_module, "DBManager", EmptyCrawlerDB)

    class ForbiddenResponse:
        status_code = 403
        headers = {}

        def close(self):
            return None

    crawler.http_client.get = lambda _url, **_kwargs: ForbiddenResponse()

    saved_path = crawler._download_image(
        "https://cdn.example.test/forbidden.jpg",
        str(tmp_path),
    )

    assert saved_path == ""
    assert crawler.failure_tracker.build(status="empty")["reason_code"] == "access_denied"


def test_pagination_navigator_uses_single_page_defaults_when_limits_are_omitted():
    from src.crawler.pagination import PaginationNavigator

    config = DummyConfig()
    config.values.pop("crawler.pagination.max_pages")
    config.values.pop("crawler.pagination.max_allowed_pages")
    config.values["crawler.pagination.enabled"] = False

    navigator = PaginationNavigator(
        config,
        lambda _url: "<html><body>single page</body></html>",
        AllowAllRobots(),
        lambda: None,
    )

    pages = list(navigator.iter_pages("https://example.test/gallery"))

    assert pages == [
        ("https://example.test/gallery", "<html><body>single page</body></html>")
    ]
    assert navigator.diagnostics()["pagination_enabled"] is False


def test_image_media_discovery_never_calls_external_ai_api(monkeypatch):
    from src.inference.api_adapter import APIModelAdapter

    config = DummyConfig()
    config.values["crawler.llm_extraction.enabled"] = True
    crawler = GeneralImageCrawler(config)
    api_calls = []

    monkeypatch.setattr(
        APIModelAdapter,
        "call_text_api",
        lambda *_args, **_kwargs: api_calls.append(True),
    )

    urls = crawler._extract_image_urls(
        "https://example.test/gallery",
        "<html><body><p>No media assets</p></body></html>",
    )

    assert urls == []
    assert api_calls == []


def test_image_extraction_preserves_dom_order_while_deduplicating():
    crawler = GeneralImageCrawler(DummyConfig())

    urls = crawler._extract_image_urls(
        "https://example.test/gallery/",
        """
        <html><body>
          <img src="/media/first.jpg">
          <img src="/media/second.jpg">
          <img src="/media/first.jpg">
        </body></html>
        """,
    )

    assert urls[:2] == [
        "https://example.test/media/first.jpg",
        "https://example.test/media/second.jpg",
    ]


def test_video_extraction_preserves_dom_order_while_deduplicating():
    crawler = GeneralVideoCrawler(DummyConfig())

    urls = crawler._extract_video_urls(
        "https://example.test/watch/",
        """
        <html><body>
          <video src="/media/first.mp4"></video>
          <video src="/media/second.mp4"></video>
          <video src="/media/first.mp4"></video>
        </body></html>
        """,
    )

    assert urls[:2] == [
        "https://example.test/media/first.mp4",
        "https://example.test/media/second.mp4",
    ]


def test_failed_image_candidate_does_not_consume_download_limit(tmp_path):
    config = DummyConfig()
    config.values["crawler.max_images_to_download"] = 1
    crawler = GeneralImageCrawler(config)
    attempts = []

    crawler._fetch_html = lambda _url: (
        "<img src='/too-small.jpg'><img src='/real.jpg'>"
    )

    def fake_download(url, _save_dir, source_page_url=None):
        attempts.append(url)
        if url.endswith("too-small.jpg"):
            return ""
        target = tmp_path / "real.jpg"
        target.write_bytes(b"fake image")
        return str(target)

    crawler._download_image = fake_download

    saved_paths = crawler.crawl("https://example.test/gallery", str(tmp_path))

    assert saved_paths == [str(tmp_path / "real.jpg")]
    assert attempts == [
        "https://example.test/too-small.jpg",
        "https://example.test/real.jpg",
    ]


def test_failed_video_candidate_does_not_consume_download_limit(tmp_path):
    config = DummyConfig()
    config.values["crawler.max_videos_to_download"] = 1
    crawler = GeneralVideoCrawler(config)
    attempts = []

    crawler._fetch_html = lambda _url: (
        "<video src='/broken.mp4'></video><video src='/real.mp4'></video>"
    )

    def fake_download(url, _save_dir, source_page_url=None):
        attempts.append(url)
        if url.endswith("broken.mp4"):
            return ""
        target = tmp_path / "real.mp4"
        target.write_bytes(b"fake video")
        return str(target)

    crawler._download_video = fake_download

    saved_paths = crawler.crawl("https://example.test/watch", str(tmp_path))

    assert saved_paths == [str(tmp_path / "real.mp4")]
    assert attempts == [
        "https://example.test/broken.mp4",
        "https://example.test/real.mp4",
    ]


def test_video_download_sends_scoped_credentials_to_media_request(
    tmp_path,
    monkeypatch,
):
    import src.db.db_manager as db_manager_module

    config = DummyConfig()
    _enable_request_credentials(config)
    crawler = GeneralVideoCrawler(config)
    monkeypatch.setattr(db_manager_module, "DBManager", EmptyCrawlerDB)
    captured_headers = {}

    class FakeResponse:
        status_code = 200
        headers = {"content-length": "13"}

        def iter_content(self, chunk_size):
            del chunk_size
            yield b"video payload"

        def close(self):
            return None

    def fake_get(_url, **kwargs):
        captured_headers.update(kwargs["headers"])
        return FakeResponse()

    crawler.http_client.get = fake_get

    saved_path = crawler._download_video(
        "https://cdn.example.test/protected.mp4",
        str(tmp_path),
        source_page_url="https://example.test/watch?token=hidden#player",
    )

    assert saved_path
    assert captured_headers["Authorization"] == "Bearer media-secret"
    assert captured_headers["Cookie"] == "session=cookie-secret"
    assert captured_headers["Referer"] == "https://example.test/"


def test_video_download_records_size_limit_failure(tmp_path, monkeypatch):
    import src.db.db_manager as db_manager_module

    config = DummyConfig()
    config.values["crawler.security.max_video_bytes"] = 4
    crawler = GeneralVideoCrawler(config)
    monkeypatch.setattr(db_manager_module, "DBManager", EmptyCrawlerDB)

    class OversizeResponse:
        status_code = 200
        headers = {"Content-Length": "10"}

        def iter_content(self, chunk_size):
            del chunk_size
            yield b"0123456789"

        def close(self):
            return None

    crawler.http_client.get = lambda _url, **_kwargs: OversizeResponse()

    saved_path = crawler._download_video(
        "https://cdn.example.test/oversize.mp4",
        str(tmp_path),
    )

    assert saved_path == ""
    assert crawler.failure_tracker.build(status="empty")["reason_code"] == "size_limit"


def test_video_download_rejects_player_html_instead_of_registering_fake_mp4(
    tmp_path,
    monkeypatch,
):
    import src.db.db_manager as db_manager_module

    config = DummyConfig()
    crawler = GeneralVideoCrawler(config)
    monkeypatch.setattr(db_manager_module, "DBManager", EmptyCrawlerDB)

    class PlayerPageResponse:
        status_code = 200
        headers = {
            "content-length": "45",
            "content-type": "video/mp4",
        }

        def iter_content(self, chunk_size):
            del chunk_size
            yield b"<!DOCTYPE html><html><body>player</body></html>"

        def close(self):
            return None

    crawler.http_client.get = lambda _url, **_kwargs: PlayerPageResponse()

    saved_path = crawler._download_video(
        "https://player.example.test/embed/123",
        str(tmp_path),
    )

    assert saved_path == ""
    assert not list(tmp_path.glob("*.mp4"))
    assert not list(tmp_path.glob("*.tmp"))
    assert crawler.failure_tracker.build(status="empty")["reason_code"] == "format_unavailable"


def test_crawl_manifest_writer_never_overwrites_same_second_runs(tmp_path, monkeypatch):
    from src.crawler import manifest as manifest_module

    class FixedDateTime:
        @staticmethod
        def now(_timezone):
            return datetime(2026, 6, 15, 8, 30, 0, tzinfo=timezone.utc)

    class ManifestConfig:
        def get(self, key, default=None):
            values = {
                "storage.reports_dir": str(tmp_path),
                "crawler.provenance_manifest_subdir": "crawl_manifests",
            }
            return values.get(key, default)

    monkeypatch.setattr(manifest_module, "datetime", FixedDateTime)
    writer = manifest_module.CrawlManifestWriter(ManifestConfig())
    write_options = {
        "media_type": "image",
        "source_page_url": "https://example.com/gallery",
        "request_options": {"browser_fallback": {}},
        "assets": [],
        "diagnostics": {"status": "empty"},
    }

    first_path = writer.write(**write_options)
    second_path = writer.write(**write_options)

    assert first_path != second_path
    assert tmp_path.joinpath("crawl_manifests").exists()
    assert len(list(tmp_path.joinpath("crawl_manifests").glob("*.json"))) == 2


def test_content_hash_index_reuses_canonical_file_for_duplicate_content(tmp_path):
    from src.crawler.content_hash_index import ContentHashIndex

    config = DummyConfig()
    config.values["crawler.content_hash_dedup.enabled"] = True
    config.values["crawler.content_hash_index_path"] = str(tmp_path / "index" / "content_hashes.json")
    first_path = tmp_path / "first.mp4"
    second_path = tmp_path / "second.mp4"
    first_path.write_bytes(b"same video payload")
    second_path.write_bytes(b"same video payload")

    index = ContentHashIndex(config)
    first_result = index.register_download(str(first_path), media_type="video")
    second_result = index.register_download(str(second_path), media_type="video")

    assert first_result["duplicate_content"] is False
    assert second_result["duplicate_content"] is True
    assert second_result["local_path"] == str(first_path.resolve())
    assert second_result["duplicate_of"] == str(first_path.resolve())
    assert len(second_result["content_hash"]) == 64
    assert first_path.exists()
    assert not second_path.exists()


def test_video_crawler_records_content_hash_deduplication_in_assets(tmp_path):
    config = DummyConfig()
    config.values["storage.raw_data_dir"] = str(tmp_path)
    config.values["crawler.content_hash_dedup.enabled"] = True
    config.values["crawler.content_hash_index_path"] = str(tmp_path / "index" / "content_hashes.json")
    crawler = GeneralVideoCrawler(config)
    first_url = "https://cdn.example.test/first.mp4"
    second_url = "https://cdn.example.test/second.mp4"

    class FakeResponse:
        status_code = 200

        def __init__(self):
            self.headers = {"content-length": "18"}

        def iter_content(self, chunk_size):
            del chunk_size
            yield b"same video payload"

        def close(self):
            return None

    crawler.http_client.get = lambda *_args, **_kwargs: FakeResponse()
    first_path = crawler._download_video(first_url, str(tmp_path))
    second_path = crawler._download_video(second_url, str(tmp_path))

    assert first_path == second_path
    assert crawler._download_metadata_by_url[first_url]["duplicate_content"] is False
    assert crawler._download_metadata_by_url[second_url]["duplicate_content"] is True
    assert crawler._download_metadata_by_url[second_url]["duplicate_of"] == first_path
    assert len(crawler._download_metadata_by_url[second_url]["content_hash"]) == 64


def test_video_crawler_keeps_duplicate_sources_but_counts_unique_files(tmp_path):
    config = DummyConfig()
    config.values["storage.raw_data_dir"] = str(tmp_path)
    config.values["crawler.content_hash_dedup.enabled"] = True
    config.values["crawler.content_hash_index_path"] = str(tmp_path / "index" / "content_hashes.json")
    crawler = GeneralVideoCrawler(config)

    class AllowingRobotsChecker:
        def evaluate(self, _url):
            return {"allowed": True, "robots_allowed": True, "stage": "robots"}

    class FakeResponse:
        status_code = 200

        def __init__(self):
            self.headers = {"content-length": "18"}

        def iter_content(self, chunk_size):
            del chunk_size
            yield b"same video payload"

        def close(self):
            return None

    crawler.robots_checker = AllowingRobotsChecker()
    crawler._fetch_html = lambda _url: "<html></html>"
    crawler._extract_video_urls = lambda *_args: [
        "https://cdn.example.test/first.mp4",
        "https://cdn.example.test/second.mp4",
    ]
    crawler.http_client.get = lambda *_args, **_kwargs: FakeResponse()

    result = crawler.crawl_with_diagnostics("https://example.test/watch")

    assert len(result["saved_paths"]) == 1
    assert len(result["assets"]) == 2
    assert result["assets"][0]["duplicate_content"] is False
    assert result["assets"][1]["duplicate_content"] is True
    assert result["diagnostics"]["saved_count"] == 1
    assert result["diagnostics"]["source_count"] == 2
    assert result["diagnostics"]["duplicate_content_count"] == 1


def test_video_crawler_reuses_existing_url_file_with_content_hash_metadata(tmp_path):
    config = DummyConfig()
    config.values["storage.raw_data_dir"] = str(tmp_path)
    config.values["crawler.content_hash_dedup.enabled"] = True
    config.values["crawler.content_hash_index_path"] = str(tmp_path / "index" / "content_hashes.json")
    crawler = GeneralVideoCrawler(config)
    video_url = "https://cdn.example.test/reused.mp4"

    class FakeResponse:
        status_code = 200

        def __init__(self):
            self.headers = {"content-length": "13"}

        def iter_content(self, chunk_size):
            del chunk_size
            yield b"video payload"

        def close(self):
            return None

    crawler.http_client.get = lambda *_args, **_kwargs: FakeResponse()
    first_path = crawler._download_video(video_url, str(tmp_path))
    crawler._download_metadata_by_url = {}

    second_path = crawler._download_video(video_url, str(tmp_path))

    assert second_path == first_path
    assert len(crawler._download_metadata_by_url[video_url]["content_hash"]) == 64
    assert crawler._download_metadata_by_url[video_url]["duplicate_content"] is False


def test_pagination_planner_discovers_only_same_origin_page_links():
    from src.crawler.pagination import PaginationPlanner

    html = """
    <html><body>
      <nav class="pagination">
        <a href="/gallery?page=2" rel="next">下一页</a>
        <a href="/gallery?page=3">3</a>
        <a href="https://other.example/gallery?page=4">4</a>
        <a href="/account/login">登录</a>
        <a href="/gallery?page=2#items">重复链接</a>
      </nav>
    </body></html>
    """

    links = PaginationPlanner().discover(
        "https://example.test/gallery?page=1",
        html,
    )

    assert links == [
        "https://example.test/gallery?page=2",
        "https://example.test/gallery?page=3",
    ]


def test_image_crawler_follows_same_origin_pagination_up_to_max_pages(tmp_path):
    config = DummyConfig()
    config.values["storage.raw_data_dir"] = str(tmp_path)
    config.values["crawler.pagination.enabled"] = True
    config.values["crawler.pagination.max_pages"] = 2
    crawler = GeneralImageCrawler(config)
    fetched_pages = []

    class AllowingRobotsChecker:
        def evaluate(self, _url):
            return {"allowed": True, "robots_allowed": True, "stage": "robots"}

    pages = {
        "https://example.test/gallery?page=1": """
            <img src="/media/one.jpg">
            <a rel="next" href="/gallery?page=2">下一页</a>
        """,
        "https://example.test/gallery?page=2": """
            <img src="/media/two.jpg">
            <a rel="next" href="/gallery?page=3">下一页</a>
        """,
        "https://example.test/gallery?page=3": "<img src='/media/three.jpg'>",
    }

    def fake_fetch(page_url):
        fetched_pages.append(page_url)
        return pages[page_url]

    def fake_download(media_url, _save_dir, source_page_url=None):
        assert source_page_url in pages
        target = tmp_path / f"{len(list(tmp_path.glob('*.jpg'))) + 1}.jpg"
        target.write_bytes(media_url.encode("utf-8"))
        return str(target)

    crawler.robots_checker = AllowingRobotsChecker()
    crawler._fetch_html = fake_fetch
    crawler._download_image = fake_download

    result = crawler.crawl_with_diagnostics("https://example.test/gallery?page=1")

    assert fetched_pages == [
        "https://example.test/gallery?page=1",
        "https://example.test/gallery?page=2",
    ]
    assert len(result["saved_paths"]) == 2
    assert [asset["source_page_url"] for asset in result["assets"]] == fetched_pages
    assert result["diagnostics"]["pagination_enabled"] is True
    assert result["diagnostics"]["pages_visited"] == 2


def test_video_crawler_pagination_keeps_unique_files_and_all_sources(tmp_path):
    config = DummyConfig()
    config.values["storage.raw_data_dir"] = str(tmp_path)
    config.values["crawler.pagination.enabled"] = True
    config.values["crawler.pagination.max_pages"] = 2
    config.values["crawler.content_hash_dedup.enabled"] = True
    config.values["crawler.content_hash_index_path"] = str(tmp_path / "index" / "content_hashes.json")
    crawler = GeneralVideoCrawler(config)

    class AllowingRobotsChecker:
        def evaluate(self, _url):
            return {"allowed": True, "robots_allowed": True, "stage": "robots"}

    class FakeResponse:
        status_code = 200

        def __init__(self):
            self.headers = {"content-length": "18"}

        def iter_content(self, chunk_size):
            del chunk_size
            yield b"same video payload"

        def close(self):
            return None

    pages = {
        "https://example.test/videos?page=1": """
            <video src="https://cdn.example.test/first.mp4"></video>
            <a rel="next" href="/videos?page=2">下一页</a>
        """,
        "https://example.test/videos?page=2": """
            <video src="https://cdn.example.test/second.mp4"></video>
        """,
    }
    crawler.robots_checker = AllowingRobotsChecker()
    crawler._fetch_html = lambda page_url: pages[page_url]
    crawler.http_client.get = lambda *_args, **_kwargs: FakeResponse()

    result = crawler.crawl_with_diagnostics("https://example.test/videos?page=1")

    assert len(result["saved_paths"]) == 1
    assert len(result["assets"]) == 2
    assert result["assets"][0]["source_page_url"].endswith("page=1")
    assert result["assets"][1]["source_page_url"].endswith("page=2")
    assert result["diagnostics"]["pages_visited"] == 2
    assert result["diagnostics"]["duplicate_content_count"] == 1


def test_image_crawler_extracts_modern_static_image_candidates():
    crawler = GeneralImageCrawler(DummyConfig())
    html = """
    <html>
      <head>
        <meta property="og:image" content="/social/card.jpg">
        <link rel="image_src" href="/legacy/preview.png">
      </head>
      <body>
        <picture>
          <source srcset="/hero-small.webp 640w, /hero-large.jpg 1280w">
          <img data-src="//cdn.example.test/lazy.png" alt="">
        </picture>
        <img src="/plain.jpg" srcset="/plain-2x.jpg 2x, /plain-3x.webp 3x">
        <img data-srcset="/lazy-a.jpg 1x, /lazy-b.jpg 2x">
      </body>
    </html>
    """

    urls = set(crawler._extract_image_urls("https://example.test/gallery/index.html", html))

    assert "https://example.test/social/card.jpg" in urls
    assert "https://example.test/legacy/preview.png" in urls
    assert "https://example.test/hero-small.webp" in urls
    assert "https://example.test/hero-large.jpg" in urls
    assert "https://cdn.example.test/lazy.png" in urls
    assert "https://example.test/plain.jpg" in urls
    assert "https://example.test/plain-2x.jpg" in urls
    assert "https://example.test/plain-3x.webp" in urls
    assert "https://example.test/lazy-a.jpg" in urls
    assert "https://example.test/lazy-b.jpg" in urls


def test_image_crawler_extracts_background_poster_and_structured_candidates():
    crawler = GeneralImageCrawler(DummyConfig())
    html = """
    <html>
      <head>
        <script type="application/ld+json">
        {
          "@context": "https://schema.org",
          "@type": "ImageObject",
          "contentUrl": "/structured/photo.jpeg"
        }
        </script>
      </head>
      <body>
        <section style="background-image: url('/hero/background.webp')"></section>
        <article data-bg="//cdn.example.test/cards/lazy-card.png"></article>
        <div data-background-image="/tiles/tile.jpg"></div>
        <video poster="/posters/clip-poster.jpg"></video>
      </body>
    </html>
    """

    urls = set(crawler._extract_image_urls("https://example.test/gallery/", html))

    assert "https://example.test/structured/photo.jpeg" in urls
    assert "https://example.test/hero/background.webp" in urls
    assert "https://cdn.example.test/cards/lazy-card.png" in urls
    assert "https://example.test/tiles/tile.jpg" in urls
    assert "https://example.test/posters/clip-poster.jpg" in urls


def test_image_crawler_extracts_script_embedded_relative_image_candidates():
    crawler = GeneralImageCrawler(DummyConfig())
    html = """
    <html>
      <body>
        <script>
          window.__MEDIA__ = {
            hero: "/media/hero.webp",
            card: "./cards/card.jpg",
            api: "/api/gallery"
          };
        </script>
      </body>
    </html>
    """

    urls = set(crawler._extract_image_urls("https://example.test/gallery/index.html", html))

    assert "https://example.test/media/hero.webp" in urls
    assert "https://example.test/gallery/cards/card.jpg" in urls
    assert "https://example.test/api/gallery" not in urls


def test_video_crawler_extracts_modern_static_video_candidates():
    crawler = GeneralVideoCrawler(DummyConfig())
    html = """
    <html>
      <head>
        <meta property="og:video" content="/share/clip.mp4">
        <meta property="og:video:url" content="/share/stream.m3u8">
      </head>
      <body>
        <video data-src="/lazy/video.mp4"></video>
        <video>
          <source data-src="/hls/master.m3u8" type="application/vnd.apple.mpegurl">
          <source src="/fallback.webm" type="video/webm">
        </video>
        <a href="/download/movie.mov">download</a>
      </body>
    </html>
    """

    urls = set(crawler._extract_video_urls("https://media.example.test/watch", html))

    assert "https://media.example.test/share/clip.mp4" in urls
    assert "https://media.example.test/share/stream.m3u8" in urls
    assert "https://media.example.test/lazy/video.mp4" in urls
    assert "https://media.example.test/hls/master.m3u8" in urls
    assert "https://media.example.test/fallback.webm" in urls
    assert "https://media.example.test/download/movie.mov" in urls


def test_video_crawler_extracts_structured_and_script_video_candidates():
    crawler = GeneralVideoCrawler(DummyConfig())
    html = """
    <html>
      <head>
        <script type="application/ld+json">
        {
          "@context": "https://schema.org",
          "@type": "VideoObject",
          "contentUrl": "/structured/clip.mp4",
          "embedUrl": "/players/clip"
        }
        </script>
      </head>
      <body>
        <script>
          window.__VIDEO__ = {
            hls: "https://cdn.example.test/streams/master.m3u8",
            preview: "https://cdn.example.test/thumbs/poster.jpg"
          };
        </script>
      </body>
    </html>
    """

    urls = set(crawler._extract_video_urls("https://media.example.test/watch", html))

    assert "https://media.example.test/structured/clip.mp4" in urls
    assert "https://cdn.example.test/streams/master.m3u8" in urls
    assert "https://cdn.example.test/thumbs/poster.jpg" not in urls


def test_video_crawler_extracts_script_embedded_relative_video_candidates():
    crawler = GeneralVideoCrawler(DummyConfig())
    html = """
    <html>
      <body>
        <script>
          window.__PLAYER__ = {
            source: "/videos/clip.mp4",
            hls: "../streams/master.m3u8",
            poster: "/thumbs/poster.jpg",
            api: "/api/player"
          };
        </script>
      </body>
    </html>
    """

    urls = set(crawler._extract_video_urls("https://media.example.test/watch/item", html))

    assert "https://media.example.test/videos/clip.mp4" in urls
    assert "https://media.example.test/streams/master.m3u8" in urls
    assert "https://media.example.test/thumbs/poster.jpg" not in urls
    assert "https://media.example.test/api/player" not in urls


def test_video_crawler_detects_dash_manifest_in_player_config():
    crawler = GeneralVideoCrawler(DummyConfig())
    html = """
    <html>
      <body>
        <script>
          window.__PLAYER_CONFIG__ = {
            dash: "/streams/manifest.mpd",
            hls: "/streams/master.m3u8",
            poster: "/thumbs/poster.jpg"
          };
        </script>
      </body>
    </html>
    """

    urls = set(crawler._extract_video_urls("https://media.example.test/watch/item", html))

    assert "https://media.example.test/streams/manifest.mpd" in urls
    assert "https://media.example.test/streams/master.m3u8" in urls
    assert "https://media.example.test/thumbs/poster.jpg" not in urls


def test_video_crawler_reports_dash_manifest_without_downloading(tmp_path, monkeypatch):
    import src.db.db_manager as db_manager_module

    config = DummyConfig()
    config.values["crawler.dash.enabled"] = False
    crawler = GeneralVideoCrawler(config)
    manifest_url = "https://cdn.example.test/dash/manifest.mpd"
    monkeypatch.setattr(db_manager_module, "DBManager", EmptyCrawlerDB)

    def fail_if_downloaded(*_args, **_kwargs):
        raise AssertionError("DASH manifests should not be fetched as plain videos")

    crawler.http_client.get = fail_if_downloaded

    saved_path = crawler._download_video(manifest_url, str(tmp_path))

    assert saved_path == ""
    assert crawler._download_metadata_by_url[manifest_url]["unsupported_manifest"] is True
    assert crawler._download_metadata_by_url[manifest_url]["manifest_type"] == "dash"
    assert crawler._download_metadata_by_url[manifest_url]["download_supported"] is False


def test_video_crawler_diagnostics_include_unsupported_dash_manifest(tmp_path, monkeypatch):
    import src.db.db_manager as db_manager_module

    config = DummyConfig()
    config.values["crawler.dash.enabled"] = False
    crawler = GeneralVideoCrawler(config)
    manifest_url = "https://cdn.example.test/dash/manifest.mpd"
    html = f"""
    <html>
      <body>
        <script>window.player = {{ dash: "{manifest_url}" }};</script>
      </body>
    </html>
    """

    class AllowingRobotsChecker:
        def evaluate(self, _url):
            return {"allowed": True, "robots_allowed": True, "stage": "robots"}

    monkeypatch.setattr(db_manager_module, "DBManager", EmptyCrawlerDB)
    crawler.robots_checker = AllowingRobotsChecker()
    crawler._fetch_html = lambda _url: html
    crawler.http_client.get = lambda *_args, **_kwargs: (_ for _ in ()).throw(
        AssertionError("DASH manifests should not be fetched as plain videos")
    )

    result = crawler.crawl_with_diagnostics(
        "https://example.test/watch",
        str(tmp_path),
    )

    assert result["saved_paths"] == []
    assert result["diagnostics"]["status"] == "empty"
    assert result["diagnostics"]["unsupported_manifest_count"] == 1
    assert result["diagnostics"]["unsupported_manifests"][0]["source_url"] == manifest_url
    assert result["diagnostics"]["unsupported_manifests"][0]["manifest_type"] == "dash"
    assert "DASH" in result["diagnostics"]["message"]


def test_image_crawler_reports_robots_blocked_diagnostics():
    crawler = GeneralImageCrawler(DummyConfig())

    class BlockingRobotsChecker:
        def evaluate(self, _url):
            return {
                "allowed": False,
                "robots_allowed": False,
                "stage": "robots",
                "message": "robots.txt disallows this crawler path.",
            }

    crawler.robots_checker = BlockingRobotsChecker()

    result = crawler.crawl_with_diagnostics("https://example.test/private/gallery")

    assert result["saved_paths"] == []
    assert result["diagnostics"]["status"] == "blocked"
    assert result["diagnostics"]["stage"] == "robots"
    assert result["diagnostics"]["robots_allowed"] is False


def test_image_crawler_uses_browser_fallback_when_static_page_has_no_media(tmp_path):
    config = DummyConfig()
    config.values["crawler.browser_fallback.enabled"] = True
    crawler = GeneralImageCrawler(config)
    downloaded = []

    class AllowingRobotsChecker:
        def evaluate(self, _url):
            return {"allowed": True, "robots_allowed": True, "stage": "robots"}

    class FakeRenderer:
        def render(self, _url):
            return {
                "html": "<html><body><img src='/rendered-dom.jpg'></body></html>",
                "resource_urls": ["https://cdn.example.test/rendered-network.webp"],
            }

    def fake_download(url, save_dir, source_page_url=None):
        assert source_page_url == "https://example.test/dynamic-gallery"
        downloaded.append(url)
        target = tmp_path / f"{len(downloaded)}.jpg"
        target.write_bytes(b"fake image")
        return str(target)

    crawler.robots_checker = AllowingRobotsChecker()
    crawler.browser_renderer = FakeRenderer()
    crawler._fetch_html = lambda _url: "<html><body><main>No static media</main></body></html>"
    crawler._download_image = fake_download

    result = crawler.crawl_with_diagnostics("https://example.test/dynamic-gallery")

    assert result["diagnostics"]["status"] == "success"
    assert result["diagnostics"]["stage"] == "browser"
    assert result["diagnostics"]["browser_fallback_used"] is True
    assert result["diagnostics"]["source_count"] == 2
    assert result["assets"] == [
        {
            "media_type": "image",
            "source_page_url": "https://example.test/dynamic-gallery",
            "source_url": "https://example.test/rendered-dom.jpg",
            "local_path": str(tmp_path / "1.jpg"),
            "discovery_stage": "browser",
        },
        {
            "media_type": "image",
            "source_page_url": "https://example.test/dynamic-gallery",
            "source_url": "https://cdn.example.test/rendered-network.webp",
            "local_path": str(tmp_path / "2.jpg"),
            "discovery_stage": "browser",
        },
    ]
    assert "https://example.test/rendered-dom.jpg" in downloaded
    assert "https://cdn.example.test/rendered-network.webp" in downloaded


def test_image_crawler_prefer_browser_skips_static_fetch(tmp_path):
    config = DummyConfig()
    config.values["crawler.browser_fallback.enabled"] = True
    config.values["crawler.browser_fallback.prefer_browser"] = True
    crawler = GeneralImageCrawler(config)
    downloaded = []
    static_fetches = []

    class AllowingRobotsChecker:
        def evaluate(self, _url):
            return {"allowed": True, "robots_allowed": True, "stage": "robots"}

    class FakeRenderer:
        def render(self, _url):
            return {
                "html": "<html><body><img src='/browser-first.jpg'></body></html>",
                "resource_urls": [],
            }

    def track_static_fetch(url):
        static_fetches.append(url)
        return "<html><body><img src='/static.jpg'></body></html>"

    def fake_download(url, save_dir, source_page_url=None):
        downloaded.append(url)
        target = tmp_path / "browser-first.jpg"
        target.write_bytes(b"fake image")
        return str(target)

    crawler.robots_checker = AllowingRobotsChecker()
    crawler.browser_renderer = FakeRenderer()
    crawler._fetch_html = track_static_fetch
    crawler._download_image = fake_download

    result = crawler.crawl_with_diagnostics("https://example.test/dynamic-gallery")

    assert result["diagnostics"]["status"] == "success"
    assert result["diagnostics"]["stage"] == "browser"
    assert result["diagnostics"]["browser_fallback_used"] is True
    assert static_fetches == []
    assert downloaded == ["https://example.test/browser-first.jpg"]


def test_video_crawler_prefer_browser_skips_static_fetch(tmp_path):
    config = DummyConfig()
    config.values["crawler.browser_fallback.enabled"] = True
    config.values["crawler.browser_fallback.prefer_browser"] = True
    crawler = GeneralVideoCrawler(config)
    downloaded = []
    static_fetches = []

    class AllowingRobotsChecker:
        def evaluate(self, _url):
            return {"allowed": True, "robots_allowed": True, "stage": "robots"}

    class FakeRenderer:
        def render(self, _url):
            return {
                "html": "<html><body><video src='/browser-first.mp4'></video></body></html>",
                "resource_urls": [],
            }

    def track_static_fetch(url):
        static_fetches.append(url)
        return "<html><body><video src='/static.mp4'></video></body></html>"

    def fake_download(url, save_dir, source_page_url=None):
        downloaded.append(url)
        target = tmp_path / "browser-first.mp4"
        target.write_bytes(b"fake video")
        return str(target)

    crawler.robots_checker = AllowingRobotsChecker()
    crawler.browser_renderer = FakeRenderer()
    crawler._fetch_html = track_static_fetch
    crawler._download_video = fake_download

    result = crawler.crawl_with_diagnostics("https://example.test/dynamic-video")

    assert result["diagnostics"]["status"] == "success"
    assert result["diagnostics"]["stage"] == "browser"
    assert result["diagnostics"]["browser_fallback_used"] is True
    assert static_fetches == []
    assert downloaded == ["https://example.test/browser-first.mp4"]


def test_video_crawler_uses_archive_metadata_before_page_fetch(tmp_path):
    config = DummyConfig()
    config.values["crawler.archive.metadata_enabled"] = True
    crawler = GeneralVideoCrawler(config)
    static_fetches = []

    class AllowingRobotsChecker:
        def evaluate(self, _url):
            return {"allowed": True, "robots_allowed": True, "stage": "robots"}

    class FakeArchiveResolver:
        def resolve(self, _url):
            return ArchiveResolution(
                attempted=True,
                candidates=["https://archive.org/download/item/small.mp4"],
                metadata_url="https://archive.org/metadata/item",
                skipped_oversize_count=2,
            )

    def track_static_fetch(url):
        static_fetches.append(url)
        return "<html><body></body></html>"

    def fake_download(url, save_dir, source_page_url=None):
        target = tmp_path / "small.mp4"
        target.write_bytes(b"video")
        return str(target)

    crawler.robots_checker = AllowingRobotsChecker()
    crawler.archive_resolver = FakeArchiveResolver()
    crawler._fetch_html = track_static_fetch
    crawler._download_video = fake_download

    result = crawler.crawl_with_diagnostics("https://archive.org/details/item")

    assert result["saved_paths"] == [str(tmp_path / "small.mp4")]
    assert result["diagnostics"]["stage"] == "metadata"
    assert result["diagnostics"]["archive_metadata"] == {
        "attempted": True,
        "metadata_url": "https://archive.org/metadata/item",
        "candidate_count": 1,
        "skipped_oversize_count": 2,
        "error": None,
    }
    assert static_fetches == []


def test_video_crawler_uses_external_resolver_after_generic_paths_are_empty(tmp_path):
    config = DummyConfig()
    config.values.update(
        {
            "crawler.external_resolver.enabled": True,
            "crawler.external_resolver.mode": "auto",
            "crawler.external_resolver.default_quality": "balanced",
            "crawler.external_resolver.default_max_height": 1080,
            "crawler.external_resolver.allow_separate_av": True,
        }
    )
    crawler = GeneralVideoCrawler(config)
    crawler.robots_checker = AllowAllRobots()
    crawler._fetch_html = lambda _url: "<html><body>No media</body></html>"
    plan = VideoAcquisitionPlan(
        kind="direct",
        provider="yt_dlp",
        source_url="https://example.test/watch/1",
        video=ResolvedMediaStream(
            "https://cdn.example.test/video.mp4?token=secret",
            "1080",
            "https",
            "mp4",
            vcodec="avc1",
            acodec="mp4a",
        ),
    )

    class FakeResolver:
        def resolve(self, _url, options):
            assert options.quality == "balanced"
            return VideoResolutionResult(
                plan,
                None,
                {
                    "resolver_attempted": True,
                    "resolver_provider": "yt_dlp",
                    "resolver_protocol": "https",
                    "resolver_format": "1080",
                },
            )

    class FakeExecutor:
        def execute(self, resolved_plan, _save_dir):
            assert resolved_plan is plan
            target = tmp_path / "resolved.mp4"
            target.write_bytes(b"video")
            return VideoAcquisitionExecutionResult(path=str(target))

    crawler.external_resolver = FakeResolver()
    crawler.acquisition_executor = FakeExecutor()

    result = crawler.crawl_with_diagnostics(
        "https://example.test/watch/1",
        str(tmp_path),
    )

    assert result["saved_paths"] == [str(tmp_path / "resolved.mp4")]
    assert result["diagnostics"]["status"] == "success"
    assert result["diagnostics"]["stage"] == "resolver"
    assert result["diagnostics"]["resolver_attempted"] is True
    assert result["diagnostics"]["resolver_provider"] == "yt_dlp"
    assert result["diagnostics"]["ffmpeg_used"] is False


def test_video_crawler_uses_default_raw_dir_for_external_resolver(tmp_path):
    raw_dir = tmp_path / "raw"
    config = DummyConfig()
    config.values.update(
        {
            "storage.raw_data_dir": str(raw_dir),
            "crawler.external_resolver.enabled": True,
            "crawler.external_resolver.mode": "auto",
            "crawler.external_resolver.default_quality": "balanced",
            "crawler.external_resolver.default_max_height": 1080,
            "crawler.external_resolver.allow_separate_av": True,
        }
    )
    crawler = GeneralVideoCrawler(config)
    crawler.robots_checker = AllowAllRobots()
    crawler._fetch_html = lambda _url: "<html><body>No media</body></html>"
    plan = VideoAcquisitionPlan(
        kind="direct",
        provider="yt_dlp",
        source_url="https://example.test/watch/1",
        video=ResolvedMediaStream(
            "https://cdn.example.test/video.mp4",
            "360",
            "https",
            "mp4",
            vcodec="avc1",
            acodec="mp4a",
        ),
    )

    class FakeResolver:
        def resolve(self, _url, _options):
            return VideoResolutionResult(plan, None, {"resolver_attempted": True})

    class FakeExecutor:
        def execute(self, _resolved_plan, save_dir):
            assert save_dir == str(raw_dir)
            raw_dir.mkdir(parents=True, exist_ok=True)
            target = raw_dir / "resolved.mp4"
            target.write_bytes(b"video")
            return VideoAcquisitionExecutionResult(path=str(target))

    crawler.external_resolver = FakeResolver()
    crawler.acquisition_executor = FakeExecutor()

    result = crawler.crawl_with_diagnostics("https://example.test/watch/1")

    assert result["saved_paths"] == [str(raw_dir / "resolved.mp4")]
    assert result["diagnostics"]["stage"] == "resolver"


def test_video_crawler_does_not_call_external_resolver_when_mode_is_off():
    config = DummyConfig()
    config.values.update(
        {
            "crawler.external_resolver.enabled": True,
            "crawler.external_resolver.mode": "off",
        }
    )
    crawler = GeneralVideoCrawler(config)
    crawler.robots_checker = AllowAllRobots()
    crawler._fetch_html = lambda _url: "<html><body>No media</body></html>"

    class UnexpectedResolver:
        def resolve(self, _url, _options):
            raise AssertionError("resolver must not be called")

    crawler.external_resolver = UnexpectedResolver()

    result = crawler.crawl_with_diagnostics("https://example.test/watch/1")

    assert result["saved_paths"] == []
    assert result["diagnostics"]["reason_code"] == "no_media"
    assert result["diagnostics"]["resolver_attempted"] is False


def test_image_browser_fallback_saves_embedded_images_without_data_uri_provenance(tmp_path):
    config = DummyConfig()
    config.values["crawler.browser_fallback.enabled"] = True
    crawler = GeneralImageCrawler(config)

    class FakeRenderer:
        def render(self, _url):
            return {
                "html": "<html><body></body></html>",
                "resource_urls": [],
                "media_urls": {"image": [], "video": []},
                "embedded_images": [
                    {
                        "source_url": "blob:https://example.test/image",
                        "data_url": "data:image/png;base64,c21hbGw=",
                    }
                ],
                "sniffed_body_count": 1,
                "skipped_oversize_body_count": 0,
            }

    class FakeStore:
        def save(self, _data_url, save_dir, *, source_page_url):
            assert source_page_url == "https://example.test/gallery"
            path = tmp_path / "embedded.png"
            path.write_bytes(b"image")
            return EmbeddedImageSaveResult(
                path=str(path),
                source_url="embedded://browser/safe-digest",
            )

    crawler.browser_renderer = FakeRenderer()
    crawler.embedded_image_store = FakeStore()

    saved_paths = crawler._crawl_browser_candidates(
        "https://example.test/gallery",
        str(tmp_path),
    )

    assert saved_paths == [str(tmp_path / "embedded.png")]
    assert crawler._last_crawl_assets[0]["source_url"] == "embedded://browser/safe-digest"
    assert crawler._last_crawl_assets[0]["discovery_stage"] == "browser_embedded"
    assert crawler._last_browser_diagnostics["embedded_image_count"] == 1


def test_video_crawler_preserves_acquisition_execution_failure_categories():
    cases = [
        ("ffmpeg_unavailable", "ffmpeg_unavailable"),
        ("ffmpeg merge timed out", "timeout"),
        ("size_limit", "size_limit"),
    ]

    for execution_error, expected_reason in cases:
        config = DummyConfig()
        config.values.update(
            {
                "crawler.external_resolver.enabled": True,
                "crawler.external_resolver.mode": "auto",
            }
        )
        crawler = GeneralVideoCrawler(config)
        crawler.robots_checker = AllowAllRobots()
        crawler._fetch_html = lambda _url: "<html><body>No media</body></html>"
        plan = VideoAcquisitionPlan(
            kind="separate_av",
            provider="yt_dlp",
            source_url="https://example.test/watch/1",
            video=ResolvedMediaStream(
                "https://cdn.example.test/video",
                "video",
                "https",
                "mp4",
                vcodec="avc1",
                acodec="none",
            ),
            audio=ResolvedMediaStream(
                "https://cdn.example.test/audio",
                "audio",
                "https",
                "m4a",
                vcodec="none",
                acodec="mp4a",
            ),
        )

        class FakeResolver:
            def resolve(self, _url, _options):
                return VideoResolutionResult(plan, None, {"resolver_attempted": True})

        class FailingExecutor:
            def execute(self, _plan, _save_dir):
                return VideoAcquisitionExecutionResult(
                    error=execution_error,
                    ffmpeg_used=execution_error.startswith("ffmpeg"),
                    retained_parts=True,
                )

        crawler.external_resolver = FakeResolver()
        crawler.acquisition_executor = FailingExecutor()

        result = crawler.crawl_with_diagnostics("https://example.test/watch/1")

        assert result["diagnostics"]["reason_code"] == expected_reason


def test_video_resolver_inherits_browser_session_cookies_after_dynamic_probe():
    config = DummyConfig()
    config.values.update(
        {
            "crawler.browser_fallback.enabled": True,
            "crawler.external_resolver.enabled": True,
            "crawler.external_resolver.mode": "auto",
        }
    )
    crawler = GeneralVideoCrawler(config)
    crawler.robots_checker = AllowAllRobots()
    crawler._fetch_html = lambda _url: "<html><body>No media</body></html>"

    class FakeRenderer:
        def render(self, _url):
            return {
                "html": "<html><body>No media</body></html>",
                "resource_urls": [],
                "media_urls": {"image": [], "video": []},
            }

        def ephemeral_cookies(self):
            return [
                {
                    "name": "session_id",
                    "value": "browser-secret",
                    "domain": ".example.test",
                    "path": "/",
                }
            ]

    class FakeResolver:
        inherited = None

        def inherit_ephemeral_cookies(self, cookies):
            self.inherited = cookies

        def resolve(self, _url, _options):
            assert self.inherited[0]["value"] == "browser-secret"
            return VideoResolutionResult(
                None,
                "format_unavailable",
                {"resolver_attempted": True},
            )

    resolver = FakeResolver()
    crawler.browser_renderer = FakeRenderer()
    crawler.external_resolver = resolver

    result = crawler.crawl_with_diagnostics("https://example.test/watch/1")

    assert result["diagnostics"]["reason_code"] == "format_unavailable"
    assert resolver.inherited[0]["name"] == "session_id"


def test_image_browser_fallback_stops_at_candidate_attempt_limit(tmp_path):
    config = DummyConfig()
    config.values["crawler.browser_fallback.enabled"] = True
    config.values["crawler.browser_fallback.max_candidate_attempts"] = 1
    crawler = GeneralImageCrawler(config)
    attempts = []

    class FakeRenderer:
        def render(self, _url):
            return {
                "html": "<img src='/one.jpg'><img src='/two.jpg'>",
                "resource_urls": [],
            }

    crawler.browser_renderer = FakeRenderer()
    crawler._download_image = lambda url, _save_dir, **_kwargs: attempts.append(url) or ""

    saved_paths = crawler._crawl_browser_candidates(
        "https://example.test/gallery",
        str(tmp_path),
    )

    assert saved_paths == []
    assert attempts == ["https://example.test/one.jpg"]


def test_image_browser_fallback_timeout_returns_error_diagnostics():
    config = DummyConfig()
    config.values["crawler.browser_fallback.enabled"] = True
    crawler = GeneralImageCrawler(config)

    class AllowingRobotsChecker:
        def evaluate(self, _url):
            return {"allowed": True, "robots_allowed": True, "stage": "robots"}

    class FailingRenderer:
        def render(self, _url):
            raise BrowserRendererFailed("Page.goto timeout")

    crawler.robots_checker = AllowingRobotsChecker()
    crawler.browser_renderer = FailingRenderer()
    crawler._fetch_html = lambda _url: "<html><body><main>No static media</main></body></html>"

    result = crawler.crawl_with_diagnostics("https://example.test/dynamic-gallery")

    assert result["saved_paths"] == []
    assert result["diagnostics"]["status"] == "error"
    assert result["diagnostics"]["stage"] == "browser"
    assert result["diagnostics"]["browser_fallback_used"] is True
    assert result["diagnostics"]["reason_code"] == "timeout"
    assert "Page.goto timeout" in result["diagnostics"]["message"]


def test_image_static_crawl_error_returns_error_diagnostics():
    config = DummyConfig()
    crawler = GeneralImageCrawler(config)

    class AllowingRobotsChecker:
        def evaluate(self, _url):
            return {"allowed": True, "robots_allowed": True, "stage": "robots"}

    crawler.robots_checker = AllowingRobotsChecker()
    crawler._fetch_html = lambda _url: (_ for _ in ()).throw(
        ValueError("Crawler response exceeded the configured redirect limit.")
    )

    result = crawler.crawl_with_diagnostics("https://example.test/redirect-loop")

    assert result["saved_paths"] == []
    assert result["diagnostics"]["status"] == "error"
    assert result["diagnostics"]["stage"] == "request"
    assert "redirect limit" in result["diagnostics"]["message"]


def test_image_crawler_reports_structured_access_denied_diagnostics():
    crawler = GeneralImageCrawler(DummyConfig())

    class AllowingRobotsChecker:
        def evaluate(self, _url):
            return {"allowed": True, "robots_allowed": True, "stage": "robots"}

    class ForbiddenResponse:
        status_code = 403

        def close(self):
            return None

    class ForbiddenHttpClient:
        def get(self, _url, **_kwargs):
            return ForbiddenResponse()

    crawler.robots_checker = AllowingRobotsChecker()
    crawler.http_client = ForbiddenHttpClient()

    result = crawler.crawl_with_diagnostics("https://example.test/forbidden")

    assert result["diagnostics"]["status"] == "error"
    assert result["diagnostics"]["stage"] == "request"
    assert result["diagnostics"]["message"] == "HTTP 403"
    assert result["diagnostics"]["reason_code"] == "access_denied"
    assert result["diagnostics"]["reason_label"] == "服务端拒绝访问"
    assert result["diagnostics"]["next_action"]


def test_video_crawler_reports_structured_timeout_diagnostics():
    crawler = GeneralVideoCrawler(DummyConfig())

    class AllowingRobotsChecker:
        def evaluate(self, _url):
            return {"allowed": True, "robots_allowed": True, "stage": "robots"}

    crawler.robots_checker = AllowingRobotsChecker()
    crawler._fetch_html = lambda _url: (_ for _ in ()).throw(
        requests.Timeout("request timed out")
    )

    result = crawler.crawl_with_diagnostics("https://example.test/slow-video")

    assert result["diagnostics"]["reason_code"] == "timeout"
    assert result["diagnostics"]["failure_events"][0]["stage"] == "request"


def test_image_crawler_reports_structured_robots_diagnostics():
    crawler = GeneralImageCrawler(DummyConfig())

    class BlockingRobotsChecker:
        def evaluate(self, _url):
            return {
                "allowed": False,
                "robots_allowed": False,
                "stage": "robots",
                "message": "robots.txt disallows this path",
                "robots_url": "https://example.test/robots.txt",
            }

    crawler.robots_checker = BlockingRobotsChecker()

    result = crawler.crawl_with_diagnostics("https://example.test/private")

    assert result["diagnostics"]["reason_code"] == "robots_disallowed"
    assert result["diagnostics"]["next_action"]


def test_image_crawler_uses_browser_content_type_media_urls_without_extensions(tmp_path):
    config = DummyConfig()
    config.values["crawler.browser_fallback.enabled"] = True
    crawler = GeneralImageCrawler(config)
    downloaded = []

    class AllowingRobotsChecker:
        def evaluate(self, _url):
            return {"allowed": True, "robots_allowed": True, "stage": "robots"}

    class FakeRenderer:
        def render(self, _url):
            return {
                "html": "<html><body><main>No rendered DOM media</main></body></html>",
                "resource_urls": ["https://cdn.example.test/asset?id=image"],
                "media_urls": {
                    "image": ["https://cdn.example.test/asset?id=image"],
                    "video": [],
                },
            }

    def fake_download(url, save_dir, source_page_url=None):
        assert source_page_url == "https://example.test/dynamic-gallery"
        downloaded.append(url)
        target = tmp_path / "extensionless-image.jpg"
        target.write_bytes(b"fake image")
        return str(target)

    crawler.robots_checker = AllowingRobotsChecker()
    crawler.browser_renderer = FakeRenderer()
    crawler._fetch_html = lambda _url: "<html><body><main>No static media</main></body></html>"
    crawler._download_image = fake_download

    result = crawler.crawl_with_diagnostics("https://example.test/dynamic-gallery")

    assert result["diagnostics"]["status"] == "success"
    assert result["assets"][0]["source_url"] == "https://cdn.example.test/asset?id=image"
    assert downloaded == ["https://cdn.example.test/asset?id=image"]


def test_image_crawler_reports_browser_candidate_diagnostics(tmp_path):
    config = DummyConfig()
    config.values["crawler.browser_fallback.enabled"] = True
    crawler = GeneralImageCrawler(config)
    downloaded = []

    class AllowingRobotsChecker:
        def evaluate(self, _url):
            return {"allowed": True, "robots_allowed": True, "stage": "robots"}

    class FakeRenderer:
        def render(self, _url):
            return {
                "html": "<html><body><img src='/rendered-dom.jpg'></body></html>",
                "resource_urls": [
                    "https://cdn.example.test/network.webp",
                    "https://api.example.test/feed.json",
                ],
                "media_urls": {
                    "image": ["https://cdn.example.test/asset?id=image"],
                    "video": [],
                },
            }

    def fake_download(url, _save_dir, source_page_url=None):
        assert source_page_url == "https://example.test/dynamic-gallery"
        downloaded.append(url)
        target = tmp_path / f"{len(downloaded)}.jpg"
        target.write_bytes(b"fake image")
        return str(target)

    crawler.robots_checker = AllowingRobotsChecker()
    crawler.browser_renderer = FakeRenderer()
    crawler._fetch_html = lambda _url: "<html><body><main>No static media</main></body></html>"
    crawler._download_image = fake_download

    result = crawler.crawl_with_diagnostics("https://example.test/dynamic-gallery")
    browser_probe = result["diagnostics"]["browser_probe"]

    assert browser_probe["status"] == "completed"
    assert browser_probe["resource_count"] == 2
    assert browser_probe["dom_candidate_count"] == 1
    assert browser_probe["sniffed_media_count"] == 1
    assert browser_probe["resource_candidate_count"] == 1
    assert browser_probe["candidate_count"] == 3
    assert browser_probe["candidate_preview"] == [
        {
            "url": "https://example.test/rendered-dom.jpg",
            "source": "rendered_dom",
        },
        {
            "url": "https://cdn.example.test/asset?id=image",
            "source": "sniffed_media",
        },
        {
            "url": "https://cdn.example.test/network.webp",
            "source": "network_resource",
        },
    ]


def test_video_crawler_uses_browser_fallback_when_static_page_has_no_media(tmp_path):
    config = DummyConfig()
    config.values["crawler.browser_fallback.enabled"] = True
    crawler = GeneralVideoCrawler(config)
    downloaded = []

    class AllowingRobotsChecker:
        def evaluate(self, _url):
            return {"allowed": True, "robots_allowed": True, "stage": "robots"}

    class FakeRenderer:
        def render(self, _url):
            return {
                "html": "<html><body><video src='/rendered-dom.mp4'></video></body></html>",
                "resource_urls": ["https://cdn.example.test/rendered-stream.m3u8"],
            }

    def fake_download(url, save_dir, source_page_url=None):
        assert source_page_url == "https://example.test/dynamic-video"
        downloaded.append(url)
        target = tmp_path / f"{len(downloaded)}.mp4"
        target.write_bytes(b"fake video")
        return str(target)

    crawler.robots_checker = AllowingRobotsChecker()
    crawler.browser_renderer = FakeRenderer()
    crawler._fetch_html = lambda _url: "<html><body><main>No static media</main></body></html>"
    crawler._download_video = fake_download

    result = crawler.crawl_with_diagnostics("https://example.test/dynamic-video")

    assert result["diagnostics"]["status"] == "success"
    assert result["diagnostics"]["stage"] == "browser"
    assert result["diagnostics"]["browser_fallback_used"] is True
    assert result["diagnostics"]["source_count"] == 2
    assert result["assets"] == [
        {
            "media_type": "video",
            "source_page_url": "https://example.test/dynamic-video",
            "source_url": "https://example.test/rendered-dom.mp4",
            "local_path": str(tmp_path / "1.mp4"),
            "discovery_stage": "browser",
        },
        {
            "media_type": "video",
            "source_page_url": "https://example.test/dynamic-video",
            "source_url": "https://cdn.example.test/rendered-stream.m3u8",
            "local_path": str(tmp_path / "2.mp4"),
            "discovery_stage": "browser",
        },
    ]
    assert "https://example.test/rendered-dom.mp4" in downloaded
    assert "https://cdn.example.test/rendered-stream.m3u8" in downloaded


def test_video_browser_fallback_stops_after_download_target_is_reached(tmp_path):
    config = DummyConfig()
    config.values["crawler.browser_fallback.enabled"] = True
    config.values["crawler.max_videos_to_download"] = 1
    crawler = GeneralVideoCrawler(config)
    attempts = []

    class FakeRenderer:
        def render(self, _url):
            return {
                "html": "<video src='/one.mp4'></video><video src='/two.mp4'></video>",
                "resource_urls": [],
            }

    def fake_download(url, _save_dir, **_kwargs):
        attempts.append(url)
        target = tmp_path / "video.mp4"
        target.write_bytes(b"video")
        return str(target)

    crawler.browser_renderer = FakeRenderer()
    crawler._download_video = fake_download

    saved_paths = crawler._crawl_browser_candidates(
        "https://example.test/watch",
        str(tmp_path),
    )

    assert len(saved_paths) == 1
    assert attempts == ["https://example.test/one.mp4"]


def test_video_browser_fallback_timeout_returns_error_diagnostics():
    config = DummyConfig()
    config.values["crawler.browser_fallback.enabled"] = True
    crawler = GeneralVideoCrawler(config)

    class AllowingRobotsChecker:
        def evaluate(self, _url):
            return {"allowed": True, "robots_allowed": True, "stage": "robots"}

    class FailingRenderer:
        def render(self, _url):
            raise BrowserRendererFailed("Page.goto timeout")

    crawler.robots_checker = AllowingRobotsChecker()
    crawler.browser_renderer = FailingRenderer()
    crawler._fetch_html = lambda _url: "<html><body><main>No static media</main></body></html>"

    result = crawler.crawl_with_diagnostics("https://example.test/dynamic-video")

    assert result["saved_paths"] == []
    assert result["diagnostics"]["status"] == "error"
    assert result["diagnostics"]["stage"] == "browser"
    assert result["diagnostics"]["browser_fallback_used"] is True
    assert result["diagnostics"]["reason_code"] == "timeout"
    assert "Page.goto timeout" in result["diagnostics"]["message"]


def test_video_static_crawl_error_returns_error_diagnostics():
    config = DummyConfig()
    crawler = GeneralVideoCrawler(config)

    class AllowingRobotsChecker:
        def evaluate(self, _url):
            return {"allowed": True, "robots_allowed": True, "stage": "robots"}

    crawler.robots_checker = AllowingRobotsChecker()
    crawler._fetch_html = lambda _url: (_ for _ in ()).throw(
        ValueError("Crawler response exceeded the configured redirect limit.")
    )

    result = crawler.crawl_with_diagnostics("https://example.test/redirect-loop")

    assert result["saved_paths"] == []
    assert result["diagnostics"]["status"] == "error"
    assert result["diagnostics"]["stage"] == "request"
    assert "redirect limit" in result["diagnostics"]["message"]


def test_video_crawler_uses_browser_content_type_media_urls_without_extensions(tmp_path):
    config = DummyConfig()
    config.values["crawler.browser_fallback.enabled"] = True
    crawler = GeneralVideoCrawler(config)
    downloaded = []

    class AllowingRobotsChecker:
        def evaluate(self, _url):
            return {"allowed": True, "robots_allowed": True, "stage": "robots"}

    class FakeRenderer:
        def render(self, _url):
            return {
                "html": "<html><body><main>No rendered DOM media</main></body></html>",
                "resource_urls": ["https://cdn.example.test/asset?id=video"],
                "media_urls": {
                    "image": [],
                    "video": ["https://cdn.example.test/asset?id=video"],
                },
            }

    def fake_download(url, save_dir, source_page_url=None):
        assert source_page_url == "https://example.test/dynamic-video"
        downloaded.append(url)
        target = tmp_path / "extensionless-video.mp4"
        target.write_bytes(b"fake video")
        return str(target)

    crawler.robots_checker = AllowingRobotsChecker()
    crawler.browser_renderer = FakeRenderer()
    crawler._fetch_html = lambda _url: "<html><body><main>No static media</main></body></html>"
    crawler._download_video = fake_download

    result = crawler.crawl_with_diagnostics("https://example.test/dynamic-video")

    assert result["diagnostics"]["status"] == "success"
    assert result["assets"][0]["source_url"] == "https://cdn.example.test/asset?id=video"
    assert downloaded == ["https://cdn.example.test/asset?id=video"]


def test_video_crawler_reports_browser_candidate_diagnostics(tmp_path):
    config = DummyConfig()
    config.values["crawler.browser_fallback.enabled"] = True
    crawler = GeneralVideoCrawler(config)
    downloaded = []

    class AllowingRobotsChecker:
        def evaluate(self, _url):
            return {"allowed": True, "robots_allowed": True, "stage": "robots"}

    class FakeRenderer:
        def render(self, _url):
            return {
                "html": "<html><body><video src='/rendered-dom.mp4'></video></body></html>",
                "resource_urls": [
                    "https://cdn.example.test/rendered-stream.m3u8",
                    "https://api.example.test/player.json",
                ],
                "media_urls": {
                    "image": [],
                    "video": ["https://cdn.example.test/asset?id=video"],
                },
            }

    def fake_download(url, _save_dir, source_page_url=None):
        assert source_page_url == "https://example.test/dynamic-video"
        downloaded.append(url)
        target = tmp_path / f"{len(downloaded)}.mp4"
        target.write_bytes(b"fake video")
        return str(target)

    crawler.robots_checker = AllowingRobotsChecker()
    crawler.browser_renderer = FakeRenderer()
    crawler._fetch_html = lambda _url: "<html><body><main>No static media</main></body></html>"
    crawler._download_video = fake_download

    result = crawler.crawl_with_diagnostics("https://example.test/dynamic-video")
    browser_probe = result["diagnostics"]["browser_probe"]

    assert browser_probe["status"] == "completed"
    assert browser_probe["resource_count"] == 2
    assert browser_probe["dom_candidate_count"] == 1
    assert browser_probe["sniffed_media_count"] == 1
    assert browser_probe["resource_candidate_count"] == 1
    assert browser_probe["candidate_count"] == 3
    assert browser_probe["candidate_preview"] == [
        {
            "url": "https://example.test/rendered-dom.mp4",
            "source": "rendered_dom",
        },
        {
            "url": "https://cdn.example.test/asset?id=video",
            "source": "sniffed_media",
        },
        {
            "url": "https://cdn.example.test/rendered-stream.m3u8",
            "source": "network_resource",
        },
    ]
