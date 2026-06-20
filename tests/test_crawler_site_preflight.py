import copy

import pytest

from src.config.config_manager import ConfigManager
from src.crawler.robots_policy import RobotsComplianceChecker
from src.crawler.site_preflight import PreflightFetchResult, SiteCapabilityAnalyzer


class FakeRobotsResponse:
    status_code = 200
    headers = {"content-type": "text/plain"}
    encoding = "utf-8"

    def __init__(self, text):
        self._payload = text.encode("utf-8")

    def iter_content(self, chunk_size):
        del chunk_size
        yield self._payload

    def close(self):
        return None


class FakeRobotsHttpClient:
    def __init__(self, text):
        self.text = text

    def get(self, _url, **_kwargs):
        return FakeRobotsResponse(self.text)


def test_robots_checker_extracts_sitemap_directives():
    config = ConfigManager()
    backup = copy.deepcopy(config._config)
    robots_text = """
    User-agent: *
    Allow: /
    Sitemap: https://example.com/sitemap.xml
    sitemap: https://example.com/media-sitemap.xml
    """
    try:
        checker = RobotsComplianceChecker(config, FakeRobotsHttpClient(robots_text))

        result = checker.evaluate("https://example.com/gallery")

        assert result["allowed"] is True
        assert result["sitemap_urls"] == [
            "https://example.com/sitemap.xml",
            "https://example.com/media-sitemap.xml",
        ]
    finally:
        config._config = backup


@pytest.fixture
def analyzer(monkeypatch):
    config = ConfigManager()
    backup = copy.deepcopy(config._config)
    config.set("crawler.browser_fallback.enabled", False)
    config.set("crawler.allowed_image_extensions", [".jpg", ".jpeg", ".png", ".webp"])
    config.set("crawler.allowed_video_extensions", [".mp4", ".webm", ".m3u8", ".mpd"])
    config.set("crawler.media_filters.default_exclude_path_keywords", ["logo", "avatar"])
    analyzer = SiteCapabilityAnalyzer(config)
    monkeypatch.setattr(
        analyzer.robots_checker,
        "evaluate",
        lambda _url: {
            "allowed": True,
            "robots_allowed": True,
            "robots_url": "https://example.com/robots.txt",
            "stage": "robots",
            "message": "robots.txt allows this crawl target.",
        },
    )
    yield analyzer
    config._config = backup


def test_site_preflight_detects_dynamic_gallery_signals(analyzer, monkeypatch):
    html = """
    <html>
      <head><title>Gallery</title></head>
      <body>
        <div id="__next"></div>
        <img data-src="/assets/sample.webp" loading="lazy" />
        <button>Load more</button>
        <a rel="next" href="/gallery?page=2">Next</a>
        <script>window.__DATA__ = {"items":[]}</script>
        <script src="/bundle.js"></script>
      </body>
    </html>
    """
    monkeypatch.setattr(
        analyzer,
        "_fetch_static_page",
        lambda url: PreflightFetchResult(url, 200, "text/html", html),
    )

    result = analyzer.analyze("https://example.com/gallery", media_type="image")

    assert result["status"] == "needs_review"
    assert result["page"]["title"] == "Gallery"
    assert result["signals"]["static_image_candidates"] == 1
    assert result["signals"]["lazy_media_count"] == 1
    assert result["signals"]["load_more_control_count"] == 1
    assert result["signals"]["pagination_link_count"] == 1
    assert result["candidates"]["image"][0]["url"] == "https://example.com/assets/sample.webp"
    assert result["candidates"]["image"][0]["discovery_stage"] == "static"
    assert result["recommended_options"]["browser_fallback"]["enabled"] is True
    assert result["recommended_options"]["pagination"]["enabled"] is True
    assert result["recommended_options"]["site_profile"] == "dynamic_gallery"
    assert result["recommended_options"]["media_filters"]["include_hosts"] == ["example.com"]
    assert result["recommended_options"]["media_filters"]["extensions"] == [".webp"]
    assert result["recommended_options"]["media_filters"]["exclude_path_keywords"] == ["logo", "avatar"]


def test_site_preflight_recommends_dom_selector_for_image_gallery(analyzer, monkeypatch):
    html = """
    <html>
      <body>
        <header><img src="/logo.png" /></header>
        <section class="gallery-grid product-shots">
          <figure><img src="/media/item-1.webp" /></figure>
          <figure><img src="/media/item-2.webp" /></figure>
          <figure><img src="/media/item-3.webp" /></figure>
        </section>
        <aside class="ad-rail"><img src="/ads/banner.jpg" /></aside>
      </body>
    </html>
    """
    monkeypatch.setattr(
        analyzer,
        "_fetch_static_page",
        lambda url: PreflightFetchResult(url, 200, "text/html", html),
    )

    result = analyzer.analyze("https://example.com/gallery", media_type="image")

    assert result["signals"]["static_image_candidates"] == 5
    assert result["recommended_options"]["dom_selectors"] == [
        "section.gallery-grid"
    ]


def test_site_preflight_recommends_dom_selector_for_video_player(analyzer, monkeypatch):
    html = """
    <html>
      <body>
        <div class="player-shell primary-video">
          <video controls>
            <source src="/video/training-demo.mp4" type="video/mp4" />
          </video>
        </div>
        <div class="ad-rail">
          <video src="/ads/pre-roll.mp4"></video>
        </div>
      </body>
    </html>
    """
    monkeypatch.setattr(
        analyzer,
        "_fetch_static_page",
        lambda url: PreflightFetchResult(url, 200, "text/html", html),
    )

    result = analyzer.analyze("https://example.com/watch", media_type="video")

    assert result["signals"]["static_video_candidates"] == 2
    assert result["recommended_options"]["dom_selectors"] == [
        "div.player-shell"
    ]


def test_site_preflight_surfaces_hls_video_signals(analyzer, monkeypatch):
    html = """
    <html>
      <body>
        <video><source src="/media/clip.mp4" type="video/mp4"></video>
        <script>const stream = "https://cdn.example.com/live/playlist.m3u8";</script>
      </body>
    </html>
    """
    monkeypatch.setattr(
        analyzer,
        "_fetch_static_page",
        lambda url: PreflightFetchResult(url, 200, "text/html", html),
    )

    result = analyzer.analyze("https://example.com/watch", media_type="video")

    assert result["signals"]["static_video_candidates"] == 2
    assert result["signals"]["m3u8_mention_count"] == 1
    assert result["recommended_options"]["browser_fallback"]["response_sniff_enabled"] is True
    assert any("HLS" in item["title"] for item in result["recommendations"])


def test_site_preflight_surfaces_dash_manifest_signals(analyzer, monkeypatch):
    html = """
    <html>
      <body>
        <script>
          window.__PLAYER__ = {
            dash: "https://cdn.example.com/live/manifest.mpd"
          };
        </script>
      </body>
    </html>
    """
    monkeypatch.setattr(
        analyzer,
        "_fetch_static_page",
        lambda url: PreflightFetchResult(url, 200, "text/html", html),
    )

    result = analyzer.analyze("https://example.com/watch", media_type="video")

    assert result["signals"]["static_video_candidates"] == 1
    assert result["signals"]["dash_manifest_mention_count"] == 1
    assert result["recommended_options"]["browser_fallback"]["response_sniff_enabled"] is True
    assert any("DASH" in item["title"] for item in result["recommendations"])


def test_site_preflight_redacts_sensitive_candidate_query_values(analyzer, monkeypatch):
    html = """
    <html>
      <body>
        <img src="https://cdn.example.com/a.jpg?token=secret-token&width=640&signature=secret-sig" />
      </body>
    </html>
    """
    monkeypatch.setattr(
        analyzer,
        "_fetch_static_page",
        lambda url: PreflightFetchResult(url, 200, "text/html", html),
    )

    result = analyzer.analyze("https://example.com/gallery", media_type="image")
    preview_url = result["candidates"]["image"][0]["url"]

    assert "secret-token" not in preview_url
    assert "secret-sig" not in preview_url
    assert "token=%5Bredacted%5D" in preview_url
    assert "signature=%5Bredacted%5D" in preview_url
    assert "width=640" in preview_url


def test_site_discovery_extracts_unique_same_host_links(analyzer, monkeypatch):
    html = """
    <html>
      <body>
        <a href="/gallery/page-1">One</a>
        <a href="https://example.com/gallery/page-2">Two</a>
        <a href="/gallery/page-1">Duplicate</a>
        <a href="https://external.example.net/gallery">External</a>
        <a href="mailto:team@example.com">Mail</a>
      </body>
    </html>
    """
    monkeypatch.setattr(
        analyzer,
        "_fetch_static_page",
        lambda url: PreflightFetchResult(url, 200, "text/html", html),
    )

    result = analyzer.discover_links(
        "https://example.com/gallery",
        max_links=4,
        same_host_only=True,
        include_seed=True,
    )

    assert result["status"] == "ready"
    assert result["stage"] == "link_discovery"
    assert result["links"] == [
        "https://example.com/gallery",
        "https://example.com/gallery/page-1",
        "https://example.com/gallery/page-2",
    ]
    assert result["skipped_count"] == 2


def test_site_discovery_extracts_page_links_from_sitemap_urlset(analyzer, monkeypatch):
    xml = """
    <?xml version="1.0" encoding="UTF-8"?>
    <urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
      <url><loc>https://example.com/gallery/page-1</loc></url>
      <url><loc>https://example.com/gallery/page-2</loc></url>
      <url><loc>https://cdn.example.net/asset-only</loc></url>
    </urlset>
    """
    monkeypatch.setattr(
        analyzer,
        "_fetch_static_page",
        lambda url: PreflightFetchResult(url, 200, "application/xml", xml),
    )

    result = analyzer.discover_links(
        "https://example.com/sitemap.xml",
        max_links=5,
        same_host_only=True,
        include_seed=False,
    )

    assert result["status"] == "ready"
    assert result["stage"] == "sitemap_discovery"
    assert result["links"] == [
        "https://example.com/gallery/page-1",
        "https://example.com/gallery/page-2",
    ]
    assert result["skipped_count"] == 1


def test_site_discovery_expands_sitemap_index_once(analyzer, monkeypatch):
    pages = {
        "https://example.com/sitemap.xml": """
        <sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
          <sitemap><loc>https://example.com/sitemap-gallery.xml</loc></sitemap>
          <sitemap><loc>https://example.com/sitemap-videos.xml</loc></sitemap>
        </sitemapindex>
        """,
        "https://example.com/sitemap-gallery.xml": """
        <urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
          <url><loc>https://example.com/gallery/a</loc></url>
          <url><loc>https://external.example.net/gallery/b</loc></url>
        </urlset>
        """,
        "https://example.com/sitemap-videos.xml": """
        <urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
          <url><loc>https://example.com/videos/a</loc></url>
        </urlset>
        """,
    }

    monkeypatch.setattr(
        analyzer,
        "_fetch_static_page",
        lambda url: PreflightFetchResult(url, 200, "application/xml", pages[url]),
    )

    result = analyzer.discover_links(
        "https://example.com/sitemap.xml",
        max_links=5,
        same_host_only=True,
        include_seed=False,
    )

    assert result["status"] == "ready"
    assert result["stage"] == "sitemap_discovery"
    assert result["links"] == [
        "https://example.com/gallery/a",
        "https://example.com/videos/a",
    ]
    assert result["skipped_count"] == 1


def test_site_discovery_uses_robots_sitemap_for_homepage_seed(analyzer, monkeypatch):
    pages = {
        "https://example.com/": "<html><body><main>No direct anchors</main></body></html>",
        "https://example.com/sitemap.xml": """
        <urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
          <url><loc>https://example.com/gallery/from-robots</loc></url>
          <url><loc>https://cdn.example.net/outside</loc></url>
        </urlset>
        """,
    }
    monkeypatch.setattr(
        analyzer.robots_checker,
        "evaluate",
        lambda _url: {
            "allowed": True,
            "robots_allowed": True,
            "robots_url": "https://example.com/robots.txt",
            "sitemap_urls": ["https://example.com/sitemap.xml"],
            "stage": "robots",
            "message": "robots.txt allows this crawl target.",
        },
    )
    monkeypatch.setattr(
        analyzer,
        "_fetch_static_page",
        lambda url: PreflightFetchResult(
            url,
            200,
            "application/xml" if url.endswith(".xml") else "text/html",
            pages[url],
        ),
    )

    result = analyzer.discover_links(
        "https://example.com/",
        max_links=5,
        same_host_only=True,
        include_seed=False,
    )

    assert result["status"] == "ready"
    assert result["stage"] == "sitemap_discovery"
    assert result["links"] == ["https://example.com/gallery/from-robots"]
    assert result["skipped_count"] == 1
