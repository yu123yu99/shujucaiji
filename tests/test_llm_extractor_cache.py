import unittest
import os
import json
import time
from unittest.mock import MagicMock, patch
from src.config.config_manager import ConfigManager
from src.crawler.llm_extractor import LLMMediaExtractor
from src.crawler.rules_cache import CrawlerRulesCache, RuleEngine

class TestLLMMediaExtractorCache(unittest.TestCase):
    def setUp(self):
        # 模拟配置管理器参数
        self.rules_cache_file = os.path.abspath(
            os.path.join(".tmp", "pytest", "crawler_rules_cache_temp.json")
        )
        os.makedirs(os.path.dirname(self.rules_cache_file), exist_ok=True)
        self.config_data = {
            "crawler.llm_extraction.enabled": True,
            "crawler.llm_extraction.max_html_chars": 30000,
            "crawler.llm_extraction.model_provider": "openai",
            "crawler.llm_extraction.rules_cache_enabled": True,
            "crawler.llm_extraction.rules_cache_path": self.rules_cache_file,
            "crawler.llm_extraction.rules_cache_ttl_seconds": 2,  # 设置一个很短的 TTL 便于测试过期
            "models.api.openai.api_key": "mock_key",
            "models.api.openai.base_url": "https://mock.openai.com",
            "models.api.openai.model_name": "gpt-4o",
            "models.api.rate_limit.max_retries": 1,
            "models.api.rate_limit.backoff_factor": 2.0,
            "models.api.rate_limit.initial_delay_seconds": 0.1,
            "models.api.rate_limit.request_delay_seconds": 0.0,
            "models.api.rate_limit.circuit_threshold": 5,
            "models.api.rate_limit.circuit_timeout": 60.0
        }
        self.mock_config = MagicMock(spec=ConfigManager)
        self.mock_config.get.side_effect = lambda key, default=None: self.config_data.get(key, default)
        
        # 确保开始测试前缓存文件不存在
        if os.path.exists(self.rules_cache_file):
            os.remove(self.rules_cache_file)

    def tearDown(self):
        # 清理测试生成的缓存文件
        if os.path.exists(self.rules_cache_file):
            try:
                os.remove(self.rules_cache_file)
            except Exception:
                pass

    def test_rule_engine_css_extraction(self):
        # 测试 CSS 规则提取
        html = """
        <html>
            <body>
                <div class="gallery">
                    <img src="/images/pic1.jpg"/>
                    <img data-src="https://other.com/pic2.png"/>
                </div>
            </body>
        </html>
        """
        rule = {
            "type": "css",
            "selector": "div.gallery img",
            "attribute": "src"
        }
        extracted = RuleEngine.extract(html, "http://example.com/gallery", rule)
        self.assertEqual(len(extracted), 2)
        self.assertEqual(extracted[0], "http://example.com/images/pic1.jpg")
        self.assertEqual(extracted[1], "https://other.com/pic2.png")

    def test_rule_engine_regex_extraction(self):
        # 测试正则表达式提取
        html = 'var videoUrl = "https://example.com/videos/v1.mp4"; var backup = "/videos/v2.m3u8";'
        rule = {
            "type": "regex",
            "pattern": r'(?:https://example\.com)?/videos/v\d\.(?:mp4|m3u8)'
        }
        extracted = RuleEngine.extract(html, "https://example.com", rule)
        self.assertEqual(len(extracted), 2)
        self.assertEqual(extracted[0], "https://example.com/videos/v1.mp4")
        self.assertEqual(extracted[1], "https://example.com/videos/v2.m3u8")

    def test_rules_cache_lifecycle(self):
        # 测试缓存生命周期，包括 set, get, TTL 过期, 以及 invalidate
        cache = CrawlerRulesCache(self.mock_config)
        self.assertTrue(cache.enabled)
        
        rule = {"type": "css", "selector": ".video", "attribute": "src"}
        cache.set_rule("testdomain.com", "video", rule)
        
        # 1. 验证获取缓存
        cached_rule = cache.get_rule("testdomain.com", "video")
        self.assertIsNotNone(cached_rule)
        self.assertEqual(cached_rule["selector"], ".video")
        
        # 2. 验证存入磁盘
        self.assertTrue(os.path.exists(self.rules_cache_file))
        
        # 3. 验证 TTL 过期
        time.sleep(2.5)  # 等待 TTL 2秒 过期
        cached_rule_expired = cache.get_rule("testdomain.com", "video")
        self.assertIsNone(cached_rule_expired)
        
        # 4. 验证废弃规则
        cache.set_rule("testdomain.com", "video", rule)
        cache.invalidate_rule("testdomain.com", "video")
        self.assertIsNone(cache.get_rule("testdomain.com", "video"))

    @patch("src.inference.api_adapter.APIModelAdapter.call_text_api")
    def test_llm_extractor_cache_flow(self, mock_call_text):
        # 测试大模型提取与缓存流转逻辑
        # 第一次请求：缓存未命中，调用大模型，生成并写入缓存规则
        mock_response = {
            "urls": [
                "https://domain.com/assets/img1.jpg",
                "https://domain.com/assets/img2.jpg"
            ],
            "rule": {
                "type": "css",
                "selector": ".post img",
                "attribute": "src"
            }
        }
        mock_call_text.return_value = json.dumps(mock_response)
        
        extractor = LLMMediaExtractor(self.mock_config)
        html_input_1 = """
        <html>
            <body>
                <div class="post">
                    <img src="https://domain.com/assets/img1.jpg"/>
                    <img src="https://domain.com/assets/img2.jpg"/>
                </div>
            </body>
        </html>
        """
        
        # 第一次调用
        urls_1 = extractor.extract_media_urls(html_input_1, "https://domain.com/page1", media_type="image")
        self.assertEqual(len(urls_1), 2)
        self.assertIn("https://domain.com/assets/img1.jpg", urls_1)
        mock_call_text.assert_called_once()
        
        # 验证缓存已经产生并存储了正确的规则
        cached_rule = extractor.rules_cache.get_rule("domain.com", "image")
        self.assertIsNotNone(cached_rule)
        self.assertEqual(cached_rule["selector"], ".post img")
        
        # 重置 mock 计数器
        mock_call_text.reset_mock()
        
        # 第二次请求：相同域名，不同页面内容，应从缓存规则中静态直接提取，不调用大模型
        html_input_2 = """
        <html>
            <body>
                <div class="post">
                    <img src="https://domain.com/assets/img3.jpg"/>
                </div>
            </body>
        </html>
        """
        urls_2 = extractor.extract_media_urls(html_input_2, "https://domain.com/page2", media_type="image")
        self.assertEqual(len(urls_2), 1)
        self.assertEqual(urls_2[0], "https://domain.com/assets/img3.jpg")
        mock_call_text.assert_not_called()  # 确保大模型没有被再次调用！

    @patch("src.inference.api_adapter.APIModelAdapter.call_text_api")
    def test_llm_extractor_cache_invalidation_flow(self, mock_call_text):
        # 测试缓存失效重新调用大模型流程
        # 先手动注入一条错误的缓存规则
        cache = CrawlerRulesCache(self.mock_config)
        bad_rule = {
            "type": "css",
            "selector": ".nonexistent img",  # 这条选择器在页面上是找不到任何图片的
            "attribute": "src"
        }
        cache.set_rule("baddomain.com", "image", bad_rule)
        
        extractor = LLMMediaExtractor(self.mock_config)
        extractor.rules_cache = cache  # 注入该缓存
        
        html_input = """
        <html>
            <body>
                <div class="real-post">
                    <img src="https://baddomain.com/real.jpg"/>
                </div>
            </body>
        </html>
        """
        
        # 大模型在规则失效后将被调用，返回正确的 url 和 rule
        mock_response = {
            "urls": ["https://baddomain.com/real.jpg"],
            "rule": {
                "type": "css",
                "selector": ".real-post img",
                "attribute": "src"
            }
        }
        mock_call_text.return_value = json.dumps(mock_response)
        
        urls = extractor.extract_media_urls(html_input, "https://baddomain.com/page", media_type="image")
        self.assertEqual(len(urls), 1)
        self.assertEqual(urls[0], "https://baddomain.com/real.jpg")
        
        # 验证大模型被调用了，因为缓存的 .nonexistent img 返回为空链接
        mock_call_text.assert_called_once()
        
        # 验证规则已被更新为有效的规则
        new_cached_rule = extractor.rules_cache.get_rule("baddomain.com", "image")
        self.assertEqual(new_cached_rule["selector"], ".real-post img")

    @patch("src.inference.api_adapter.APIModelAdapter.call_text_api")
    def test_llm_extractor_compatibility_with_old_format(self, mock_call_text):
        # 验证能够完美兼容旧的 list 格式，同时在此情况下不会崩溃且能正常解析出 url 列表（但不做缓存）
        mock_call_text.return_value = '["https://compat.com/pic.jpg"]'
        
        extractor = LLMMediaExtractor(self.mock_config)
        urls = extractor.extract_media_urls("<html></html>", "https://compat.com", media_type="image")
        self.assertEqual(len(urls), 1)
        self.assertEqual(urls[0], "https://compat.com/pic.jpg")
        
        # 验证没有产生缓存规则
        cached_rule = extractor.rules_cache.get_rule("compat.com", "image")
        self.assertIsNone(cached_rule)
