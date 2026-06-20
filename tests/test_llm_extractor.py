import unittest
from unittest.mock import MagicMock, patch
from src.config.config_manager import ConfigManager
from src.crawler.llm_extractor import LLMMediaExtractor

class TestLLMMediaExtractor(unittest.TestCase):
    def setUp(self):
        self.config_data = {
            "crawler.llm_extraction.enabled": True,
            "crawler.llm_extraction.max_html_chars": 30000,
            "crawler.llm_extraction.model_provider": "openai",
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

    @patch("src.inference.api_adapter.APIModelAdapter.call_text_api")
    def test_extract_media_urls_success(self, mock_call_text):
        # 模拟大模型返回带 Markdown 代码块的 JSON 结果
        mock_call_text.return_value = '```json\n[\n  "http://example.com/target_img1.jpg",\n  "http://example.com/target_img2.png"\n]\n```'
        
        extractor = LLMMediaExtractor(self.mock_config)
        self.assertTrue(extractor.enabled)
        
        html_input = "<html><body><div id='obfuscated-content'>hello</div></body></html>"
        extracted = extractor.extract_media_urls(html_input, "http://example.com", media_type="image")
        
        # 验证返回两个绝对路径链接
        self.assertEqual(len(extracted), 2)
        self.assertIn("http://example.com/target_img1.jpg", extracted)
        self.assertIn("http://example.com/target_img2.png", extracted)
        mock_call_text.assert_called_once()

    @patch("src.inference.api_adapter.APIModelAdapter.call_text_api")
    def test_extract_media_urls_with_relatives_converted(self, mock_call_text):
        # 模拟大模型返回带有混杂噪点和相对 URL 的文本，但它被大模型拼接为了绝对路径
        mock_call_text.return_value = 'Random noise... [\n  "http://example.com/path/to/media.mp4"\n] ...more noise'
        
        extractor = LLMMediaExtractor(self.mock_config)
        
        html_input = "<html><body>video inside</body></html>"
        extracted = extractor.extract_media_urls(html_input, "http://example.com/page", media_type="video")
        
        self.assertEqual(len(extracted), 1)
        self.assertEqual(extracted[0], "http://example.com/path/to/media.mp4")

    @patch("src.inference.api_adapter.APIModelAdapter.call_text_api")
    def test_extract_media_urls_disabled(self, mock_call_text):
        # 当配置关闭时，不应该发起大模型调用
        self.config_data["crawler.llm_extraction.enabled"] = False
        
        extractor = LLMMediaExtractor(self.mock_config)
        self.assertFalse(extractor.enabled)
        
        html_input = "<html><body>content</body></html>"
        extracted = extractor.extract_media_urls(html_input, "http://example.com", media_type="image")
        
        self.assertEqual(len(extracted), 0)
        mock_call_text.assert_not_called()
