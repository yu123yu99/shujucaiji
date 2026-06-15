import unittest
from unittest.mock import MagicMock, patch
from bs4 import BeautifulSoup
from src.config.config_manager import ConfigManager
from src.crawler.image_crawler import GeneralImageCrawler
from src.crawler.video_crawler import GeneralVideoCrawler
from src.crawler.browser_renderer import PlaywrightBrowserRenderer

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
