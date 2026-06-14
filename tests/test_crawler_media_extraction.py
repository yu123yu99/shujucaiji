from src.crawler.image_crawler import GeneralImageCrawler
from src.crawler.video_crawler import GeneralVideoCrawler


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
            "crawler.allowed_video_extensions": [".mp4", ".webm", ".avi", ".mov", ".mkv", ".ogg", ".m3u8"],
            "crawler.ua_pool": [],
            "crawler.proxies": [],
            "crawler.browser_fallback.enabled": False,
            "crawler.browser_fallback.timeout_ms": 5000,
            "crawler.browser_fallback.wait_until": "networkidle",
            "crawler.browser_fallback.scroll_steps": 2,
            "crawler.browser_fallback.scroll_pause_ms": 100,
        }

    def get(self, key, default=None):
        return self.values.get(key, default)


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

    def fake_download(url, save_dir):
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
    assert "https://example.test/rendered-dom.jpg" in downloaded
    assert "https://cdn.example.test/rendered-network.webp" in downloaded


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

    def fake_download(url, save_dir):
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
    assert "https://example.test/rendered-dom.mp4" in downloaded
    assert "https://cdn.example.test/rendered-stream.m3u8" in downloaded
