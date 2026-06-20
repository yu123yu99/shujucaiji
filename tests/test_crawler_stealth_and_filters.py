import unittest
import types
from unittest.mock import MagicMock, patch
from bs4 import BeautifulSoup
from src.config.config_manager import ConfigManager
from src.crawler.image_crawler import GeneralImageCrawler
from src.crawler.video_crawler import GeneralVideoCrawler
from src.crawler.browser_renderer import PlaywrightBrowserRenderer
from src.crawler.m3u8_downloader import M3U8Downloader

class TestCrawlerStealthAndFilters(unittest.TestCase):
    def setUp(self):
        # 模拟 ConfigManager
        self.config_data = {
            "crawler.download_chunk_size": 1024,
            "crawler.security.max_html_bytes": 1024 * 1024,
            "crawler.security.max_image_bytes": 1024 * 1024,
            "crawler.security.max_video_bytes": 1024 * 1024,
            "crawler.security.max_redirects": 3,
            "crawler.security.allow_private_networks": False,
            "crawler.security.allowed_ports": [80, 443],
            "crawler.headers": {"User-Agent": "TestUA"},
            "crawler.timeout_seconds": 5,
            "crawler.delay_seconds": 0.0,
            "crawler.max_retries": 1,
            "crawler.allowed_image_extensions": [".jpg", ".png"],
            "crawler.allowed_video_extensions": [".mp4"],
            "crawler.cookies": {
                "example.com": [
                    {"name": "session", "value": "123456"}
                ]
            },
            "crawler.dom_filters": {
                "example.com": {
                    "image_selectors": ["div.main-content img", "img.featured"],
                    "video_selectors": ["div.player video"]
                }
            },
            "crawler.browser_fallback.stealth_mode": True,
            "crawler.content_hash_dedup.enabled": False,
            "crawler.content_hash_dedup.chunk_size_bytes": 1048576,
            "crawler.content_hash_index_path": ""
        }
        self.mock_config = MagicMock(spec=ConfigManager)
        self.mock_config.get.side_effect = lambda key, default=None: self.config_data.get(key, default)

    def test_inject_cookies_into_headers(self):
        # 1. 验证全局配置中的 Cookie 注入
        crawler = GeneralImageCrawler(self.mock_config)
        headers = {}
        crawler._inject_cookies_into_headers("https://example.com/page", headers)
        self.assertEqual(headers.get("Cookie"), "session=123456")

        # 2. 验证非匹配域名的 Cookie 不会被注入
        headers_other = {}
        crawler._inject_cookies_into_headers("https://other.com/page", headers_other)
        self.assertNotIn("Cookie", headers_other)

        # 3. 验证单次请求 override 覆盖
        self.config_data["crawler.request_cookies"] = {"temp_auth": "xyz"}
        headers_override = {}
        crawler._inject_cookies_into_headers("https://example.com/page", headers_override)
        self.assertEqual(headers_override.get("Cookie"), "temp_auth=xyz")

        # 清理 override
        del self.config_data["crawler.request_cookies"]

    def test_inject_playwright_cookies(self):
        renderer = PlaywrightBrowserRenderer(self.mock_config)
        mock_context = MagicMock()

        # 1. 验证全局 Cookie 注入 Playwright Context
        renderer._inject_playwright_cookies(mock_context, "https://example.com/page")
        mock_context.add_cookies.assert_called_once()
        cookies_arg = mock_context.add_cookies.call_args[0][0]
        self.assertEqual(len(cookies_arg), 1)
        self.assertEqual(cookies_arg[0]["name"], "session")
        self.assertEqual(cookies_arg[0]["value"], "123456")
        self.assertEqual(cookies_arg[0]["domain"], "example.com")

        # 2. 验证单次请求 override 注入 Playwright Context (list 格式)
        mock_context.reset_mock()
        self.config_data["crawler.request_cookies"] = [{"name": "req_key", "value": "req_val"}]
        renderer._inject_playwright_cookies(mock_context, "https://example.com/page")
        cookies_arg = mock_context.add_cookies.call_args[0][0]
        self.assertEqual(cookies_arg[0]["name"], "req_key")
        self.assertEqual(cookies_arg[0]["value"], "req_val")

        del self.config_data["crawler.request_cookies"]

    def test_playwright_loads_all_profile_cookies_within_allowed_domains(self):
        self.config_data["crawler.request_cookies"] = [
            {"name": "session", "value": "page-cookie", "domain": "example.com"},
            {"name": "media", "value": "cdn-cookie", "domain": "cdn.example.com"},
        ]
        self.config_data["crawler.request_credential_allowed_domains"] = [
            "example.com",
        ]
        renderer = PlaywrightBrowserRenderer(self.mock_config)
        mock_context = MagicMock()

        renderer._inject_playwright_cookies(
            mock_context,
            "https://example.com/gallery",
        )

        cookies_arg = mock_context.add_cookies.call_args[0][0]
        assert {(cookie["name"], cookie["domain"]) for cookie in cookies_arg} == {
            ("session", "example.com"),
            ("media", "cdn.example.com"),
        }

    def test_request_credentials_are_scoped_to_allowed_domains(self):
        self.config_data["crawler.request_headers"] = {
            "Authorization": "Bearer secret-token",
        }
        self.config_data["crawler.request_cookies"] = [
            {"name": "session", "value": "secret-cookie", "domain": "example.com"},
        ]
        self.config_data["crawler.request_credential_allowed_domains"] = [
            "example.com",
        ]

        crawler = GeneralImageCrawler(self.mock_config)
        allowed_headers = crawler._get_random_headers()
        crawler._inject_cookies_into_headers(
            "https://cdn.example.com/image.jpg",
            allowed_headers,
        )
        self.assertEqual(allowed_headers["Authorization"], "Bearer secret-token")
        self.assertEqual(allowed_headers["Cookie"], "session=secret-cookie")

        blocked_headers = crawler._get_random_headers()
        crawler._inject_cookies_into_headers(
            "https://untrusted.example.net/image.jpg",
            blocked_headers,
        )
        self.assertNotIn("Authorization", blocked_headers)
        self.assertNotIn("Cookie", blocked_headers)

        self.config_data["crawler.request_cookies"] = []
        headers_only = crawler._get_random_headers()
        crawler._inject_cookies_into_headers(
            "https://example.com/image.jpg",
            headers_only,
        )
        self.assertEqual(headers_only["Authorization"], "Bearer secret-token")
        self.assertNotIn("Cookie", headers_only)

        self.config_data["crawler.request_cookies"] = [
            {"name": "session", "value": "secret-cookie", "domain": "example.com"},
        ]
        downloader = M3U8Downloader(self.mock_config)
        allowed_hls_headers = downloader._get_headers(
            "https://example.com/stream/master.m3u8"
        )
        self.assertEqual(allowed_hls_headers["Authorization"], "Bearer secret-token")
        self.assertEqual(allowed_hls_headers["Cookie"], "session=secret-cookie")

    def test_session_storage_state_is_reused_by_http_and_playwright(self):
        storage_state = {
            "cookies": [
                {
                    "name": "session",
                    "value": "session-secret",
                    "domain": ".example.com",
                    "path": "/",
                },
                {
                    "name": "cdn_auth",
                    "value": "cdn-secret",
                    "domain": "cdn.example.com",
                    "path": "/",
                },
            ],
            "origins": [
                {
                    "origin": "https://example.com",
                    "localStorage": [
                        {"name": "access_token", "value": "local-secret"},
                    ],
                }
            ],
        }
        self.config_data["crawler.request_storage_state"] = storage_state
        self.config_data["crawler.request_session_allowed_domains"] = [
            "example.com",
        ]

        crawler = GeneralVideoCrawler(self.mock_config)
        media_headers = crawler._get_random_headers()
        crawler._inject_cookies_into_headers(
            "https://cdn.example.com/protected.mp4",
            media_headers,
        )
        self.assertEqual(
            media_headers["Cookie"],
            "session=session-secret; cdn_auth=cdn-secret",
        )

        blocked_headers = crawler._get_random_headers()
        crawler._inject_cookies_into_headers(
            "https://outside.example.net/protected.mp4",
            blocked_headers,
        )
        self.assertNotIn("Cookie", blocked_headers)

        renderer = PlaywrightBrowserRenderer(self.mock_config)
        allowed_options = renderer._build_context_options(
            "https://example.com/gallery",
            user_agent=None,
        )
        self.assertEqual(allowed_options["storage_state"], storage_state)

        blocked_options = renderer._build_context_options(
            "https://outside.example.net/gallery",
            user_agent=None,
        )
        self.assertNotIn("storage_state", blocked_options)

    def test_playwright_request_headers_are_scoped_to_allowed_domains(self):
        self.config_data["crawler.request_headers"] = {
            "Authorization": "Bearer secret-token",
        }
        self.config_data["crawler.request_credential_allowed_domains"] = [
            "example.com",
        ]
        renderer = PlaywrightBrowserRenderer(self.mock_config)
        mock_page = MagicMock()

        renderer._install_scoped_request_headers(mock_page)

        mock_page.route.assert_called_once()
        route_handler = mock_page.route.call_args[0][1]

        allowed_route = MagicMock()
        allowed_request = MagicMock()
        allowed_request.url = "https://cdn.example.com/image.jpg"
        allowed_request.headers = {"Accept": "image/*"}
        route_handler(allowed_route, allowed_request)
        allowed_route.continue_.assert_called_once_with(
            headers={
                "Accept": "image/*",
                "Authorization": "Bearer secret-token",
            }
        )

        blocked_route = MagicMock()
        blocked_request = MagicMock()
        blocked_request.url = "https://untrusted.example.net/image.jpg"
        blocked_request.headers = {"Accept": "image/*"}
        route_handler(blocked_route, blocked_request)
        blocked_route.continue_.assert_called_once_with()

    def test_playwright_renderer_sniffs_relative_media_urls_from_responses(self):
        self.config_data.update(
            {
                "crawler.browser_fallback.enabled": True,
                "crawler.browser_fallback.response_sniff_enabled": True,
                "crawler.browser_fallback.sniff_mime_types": ["application/json"],
                "crawler.browser_fallback.wait_until": "networkidle",
                "crawler.browser_fallback.timeout_ms": 1000,
                "crawler.browser_fallback.scroll_steps": 0,
                "crawler.browser_fallback.scroll_pause_ms": 0,
                "crawler.browser_fallback.auto_interact": False,
                "crawler.browser_fallback.click_steps": 0,
                "crawler.browser_fallback.click_selectors": [],
                "crawler.allowed_image_extensions": [".jpg", ".png", ".webp"],
                "crawler.allowed_video_extensions": [".mp4", ".m3u8"],
            }
        )

        class FakeResponse:
            url = "https://example.com/api/gallery"
            status = 200
            headers = {"content-type": "application/json"}

            def text(self):
                return """
                {
                  "image": "/media/hero.webp",
                  "stream": "/hls/master.m3u8",
                  "absolute": "https://cdn.example.com/video.mp4",
                  "api": "/api/not-media"
                }
                """

        class FakePage:
            def __init__(self):
                self._response_handler = None

            def route(self, *_args, **_kwargs):
                return None

            def add_init_script(self, *_args, **_kwargs):
                return None

            def on(self, event_name, handler):
                if event_name == "response":
                    self._response_handler = handler

            def goto(self, *_args, **_kwargs):
                self._response_handler(FakeResponse())

            def evaluate(self, *_args, **_kwargs):
                return False

            def content(self):
                return "<html><body></body></html>"

        class FakeContext:
            def __init__(self):
                self.page = FakePage()

            def add_cookies(self, *_args, **_kwargs):
                return None

            def new_page(self):
                return self.page

            def close(self):
                return None

        class FakeBrowser:
            def new_context(self, **_kwargs):
                return FakeContext()

            def close(self):
                return None

        class FakeChromium:
            def launch(self, **_kwargs):
                return FakeBrowser()

        class FakePlaywright:
            chromium = FakeChromium()

        class FakePlaywrightContextManager:
            def __enter__(self):
                return FakePlaywright()

            def __exit__(self, *_args):
                return None

        fake_sync_api = types.SimpleNamespace(
            sync_playwright=lambda: FakePlaywrightContextManager()
        )

        renderer = PlaywrightBrowserRenderer(self.mock_config)
        with patch.dict(
            "sys.modules",
            {
                "playwright": types.SimpleNamespace(sync_api=fake_sync_api),
                "playwright.sync_api": fake_sync_api,
            },
        ):
            result = renderer.render("https://example.com/gallery")

        self.assertIn("https://example.com/media/hero.webp", result["resource_urls"])
        self.assertIn("https://example.com/hls/master.m3u8", result["resource_urls"])
        self.assertIn("https://cdn.example.com/video.mp4", result["resource_urls"])
        self.assertNotIn("https://example.com/api/not-media", result["resource_urls"])

    def test_playwright_renderer_tracks_extensionless_media_responses_by_content_type(self):
        self.config_data.update(
            {
                "crawler.browser_fallback.enabled": True,
                "crawler.browser_fallback.response_sniff_enabled": True,
                "crawler.browser_fallback.wait_until": "networkidle",
                "crawler.browser_fallback.timeout_ms": 1000,
                "crawler.browser_fallback.scroll_steps": 0,
                "crawler.browser_fallback.scroll_pause_ms": 0,
                "crawler.browser_fallback.auto_interact": False,
                "crawler.browser_fallback.click_steps": 0,
                "crawler.browser_fallback.click_selectors": [],
            }
        )

        class FakeResponse:
            status = 200

            def __init__(self, url, content_type):
                self.url = url
                self.headers = {"content-type": content_type}

            def text(self):
                return ""

        class FakePage:
            def __init__(self):
                self._response_handler = None

            def route(self, *_args, **_kwargs):
                return None

            def add_init_script(self, *_args, **_kwargs):
                return None

            def on(self, event_name, handler):
                if event_name == "response":
                    self._response_handler = handler

            def goto(self, *_args, **_kwargs):
                self._response_handler(FakeResponse("https://cdn.example.com/asset?id=img", "image/webp"))
                self._response_handler(FakeResponse("https://cdn.example.com/asset?id=video", "video/mp4"))
                self._response_handler(FakeResponse("https://cdn.example.com/api?id=meta", "application/json"))

            def evaluate(self, *_args, **_kwargs):
                return False

            def content(self):
                return "<html><body></body></html>"

        class FakeContext:
            def __init__(self):
                self.page = FakePage()

            def add_cookies(self, *_args, **_kwargs):
                return None

            def new_page(self):
                return self.page

            def close(self):
                return None

        class FakeBrowser:
            def new_context(self, **_kwargs):
                return FakeContext()

            def close(self):
                return None

        class FakeChromium:
            def launch(self, **_kwargs):
                return FakeBrowser()

        class FakePlaywright:
            chromium = FakeChromium()

        class FakePlaywrightContextManager:
            def __enter__(self):
                return FakePlaywright()

            def __exit__(self, *_args):
                return None

        fake_sync_api = types.SimpleNamespace(
            sync_playwright=lambda: FakePlaywrightContextManager()
        )

        renderer = PlaywrightBrowserRenderer(self.mock_config)
        with patch.dict(
            "sys.modules",
            {
                "playwright": types.SimpleNamespace(sync_api=fake_sync_api),
                "playwright.sync_api": fake_sync_api,
            },
        ):
            result = renderer.render("https://example.com/gallery")

        self.assertEqual(
            result["media_urls"]["image"],
            ["https://cdn.example.com/asset?id=img"],
        )
        self.assertEqual(
            result["media_urls"]["video"],
            ["https://cdn.example.com/asset?id=video"],
        )
        self.assertNotIn("https://cdn.example.com/api?id=meta", result["media_urls"]["image"])
        self.assertNotIn("https://cdn.example.com/api?id=meta", result["media_urls"]["video"])

    def test_apply_stealth_fallback(self):
        renderer = PlaywrightBrowserRenderer(self.mock_config)
        mock_page = MagicMock()

        # 模拟 playwright_stealth 导入失败以触发 JS 降级自愈代码分支
        with patch.dict("sys.modules", {"playwright_stealth": None}):
            renderer._apply_stealth(mock_page)
            mock_page.add_init_script.assert_called_once()
            script_content = mock_page.add_init_script.call_args[0][0]
            self.assertIn("webdriver", script_content)
            self.assertIn("navigator", script_content)
            self.assertIn("Intel Inc.", script_content)

    def test_dom_filters_extraction_images(self):
        crawler = GeneralImageCrawler(self.mock_config)
        
        # 模拟 HTML，含正文与侧边栏广告
        html = """
        <html>
            <body>
                <div class="main-content">
                    <img src="https://example.com/main1.jpg" />
                    <img src="https://example.com/main2.jpg" />
                </div>
                <img class="featured" src="https://example.com/featured.jpg" />
                <div class="sidebar-ad">
                    <img src="https://example.com/ad.jpg" />
                </div>
            </body>
        </html>
        """
        
        # 1. 带选择器精确抓取，应该抓到 main1, main2 和 featured，不包括 ad.jpg
        urls = crawler._extract_image_urls("https://example.com/index.html", html)
        self.assertIn("https://example.com/main1.jpg", urls)
        self.assertIn("https://example.com/main2.jpg", urls)
        self.assertIn("https://example.com/featured.jpg", urls)
        self.assertNotIn("https://example.com/ad.jpg", urls)

        # 2. 单次请求的 override dom_selectors
        self.config_data["crawler.request_dom_selectors"] = ["div.sidebar-ad"]
        urls_override = crawler._extract_image_urls("https://example.com/index.html", html)
        self.assertEqual(urls_override, ["https://example.com/ad.jpg"])
        
        # 3. 选择器不存在或无匹配时，自动 fallback 到全页提取，抓到 ad.jpg
        self.config_data["crawler.request_dom_selectors"] = ["div.non-existent-class"]
        urls_fallback = crawler._extract_image_urls("https://example.com/index.html", html)
        self.assertIn("https://example.com/ad.jpg", urls_fallback)
        self.assertEqual(len(urls_fallback), 4)

        del self.config_data["crawler.request_dom_selectors"]

    def test_dom_filters_extraction_videos(self):
        crawler = GeneralVideoCrawler(self.mock_config)
        
        html = """
        <html>
            <body>
                <div class="player">
                    <video src="https://example.com/video1.mp4"></video>
                </div>
                <div class="ad-banner">
                    <video src="https://example.com/ad.mp4"></video>
                </div>
            </body>
        </html>
        """
        # 带选择器精准过滤，只保留 video1.mp4，不含 ad.mp4
        urls = crawler._extract_video_urls("https://example.com/index.html", html)
        self.assertEqual(urls, ["https://example.com/video1.mp4"])
