import json
import re
from typing import List, Optional
from bs4 import BeautifulSoup
from urllib.parse import urljoin, urlparse

from src.config.config_manager import ConfigManager
from src.inference.api_adapter import APIModelAdapter
from src.crawler.rules_cache import CrawlerRulesCache, RuleEngine

class LLMMediaExtractor:
    """
    智能网页多媒体资源大模型提取器。
    在传统 DOM 节点解析或静态正则匹配均告失效的极端情况下，通过调用大语言模型 (VLM/LLM) 
    理解清理后的 HTML/DOM 结构，提取或推断可下载的图片、视频、流媒体 (M3U8) 的绝对链接。
    支持基于域名的提取规则缓存（SiteProfile 缓存优化），避免高频重复调用。
    完全遵循模块化和非硬编码原则。
    """
    def __init__(self, config: ConfigManager):
        self.config = config
        self.enabled = bool(self.config.get("crawler.llm_extraction.enabled", False))
        self.max_html_chars = int(self.config.get("crawler.llm_extraction.max_html_chars", 30000))
        self.provider = self.config.get("crawler.llm_extraction.model_provider", None)
        
        self.api_adapter = None
        self.rules_cache = CrawlerRulesCache(self.config)
        if self.enabled:
            try:
                # 传入指定 provider，如不指定则使用全局默认 provider
                self.api_adapter = APIModelAdapter(self.config, provider=self.provider)
            except Exception as e:
                print(f"[LLMMediaExtractor] Failed to initialize APIModelAdapter: {e}")

    def extract_media_urls(self, html_content: str, base_url: str, media_type: str = "image") -> List[str]:
        """
        根据网页 HTML 源码，让大模型分析并提取符合要求的多媒体资源绝对链接列表。
        优先读取并尝试应用缓存中的提取规则。
        """
        if not self.enabled or not html_content:
            return []

        # 1. 提取当前 URL 的域名，尝试从缓存中直接提取
        hostname = urlparse(base_url).hostname or ""
        if hostname and self.rules_cache.enabled:
            rule = self.rules_cache.get_rule(hostname, media_type)
            if rule:
                cached_urls = RuleEngine.extract(html_content, base_url, rule)
                if cached_urls:
                    print(f"[LLMMediaExtractor] Rule cache hit for {hostname} ({media_type}). Extracted {len(cached_urls)} urls.")
                    return cached_urls
                else:
                    print(f"[LLMMediaExtractor] Cached rule failed to extract urls for {hostname} ({media_type}). Invalidating cache.")
                    self.rules_cache.invalidate_rule(hostname, media_type)

        if not self.api_adapter:
            return []

        # 2. 精简 HTML 代码结构，清除 script, style, SVG, noscript 等无关节点以缩减 Token 消费
        try:
            soup = BeautifulSoup(html_content, 'html.parser')
            for tag in soup(["script", "style", "noscript", "iframe", "svg", "header", "footer", "nav"]):
                tag.decompose()
            cleaned_html = soup.prettify()
        except Exception as e:
            print(f"[LLMMediaExtractor] BeautifulSoup cleaning failed: {e}")
            cleaned_html = html_content

        # 截断在设定的最大字符数限制内
        cleaned_html = cleaned_html[:self.max_html_chars]

        # 3. 构造防注入提示词，并严格约束以 JSON 格式返回，包含提取规则与资源链接
        prompt = (
            f"You are a web crawling automation assistant. Analyze the following HTML source code from "
            f"base URL '{base_url}' and identify all downloadable raw resource URLs representing '{media_type}' assets "
            f"(e.g. raw image sources, video sources, video stream segments or playlist files like .m3u8).\n"
            f"Filter out decorative icons, badges, logos, avatars, ads, trackers, and stylesheets.\n\n"
            f"Also, deduce a reusable extraction rule (CSS Selector or Regex) that can be used to extract these resource URLs from similar pages of the same domain in the future.\n\n"
            f"Requirements:\n"
            f"1. Convert relative paths (e.g. '/assets/pic.jpg') to absolute URLs using the base URL '{base_url}'.\n"
            f"2. Your output must be a valid, raw JSON object. Do NOT write any description, explanation, or markdown syntax (like ```json).\n"
            f"Your output must adhere strictly to the following JSON structure:\n"
            f"{{\n"
            f"  \"urls\": [\"https://example.com/image1.jpg\", \"https://example.com/image2.jpg\"],\n"
            f"  \"rule\": {{\n"
            f"    \"type\": \"css\",\n"
            f"    \"selector\": \"div.gallery img\",\n"
            f"    \"attribute\": \"src\"\n"
            f"  }}\n"
            f"}}\n"
            f"Alternatively, if a regular expression is more appropriate:\n"
            f"{{\n"
            f"  \"urls\": [\"https://example.com/video.mp4\"],\n"
            f"  \"rule\": {{\n"
            f"    \"type\": \"regex\",\n"
            f"    \"pattern\": \"https://example\\\\.com/video\\\\.mp4\"\n"
            f"  }}\n"
            f"}}\n\n"
            f"HTML SOURCE CODE:\n"
            f"---------------------------------\n"
            f"{cleaned_html}\n"
            f"---------------------------------\n"
        )

        try:
            response_text = self.api_adapter.call_text_api(prompt)
            # 对模型输出的带有 Markdown 或多余字符的结果进行清洗截取
            cleaned_json_text = self._extract_json_block(response_text)
            
            data = json.loads(cleaned_json_text)
            
            # 支持两种格式：新格式(JSON dict)和旧格式(JSON list)
            extracted_urls = []
            rule = None
            if isinstance(data, dict):
                extracted_urls = data.get("urls", [])
                rule = data.get("rule")
            elif isinstance(data, list):
                extracted_urls = data
                
            if isinstance(extracted_urls, list):
                valid_urls = []
                for url in extracted_urls:
                    url_str = str(url).strip()
                    parsed = urlparse(url_str)
                    if parsed.scheme in ('http', 'https') and parsed.netloc:
                        valid_urls.append(url_str)
                
                # 如果提取出了有效资源链接且规则存在，保存至缓存
                if valid_urls and hostname and rule and isinstance(rule, dict):
                    rule_type = str(rule.get("type", "")).lower()
                    if rule_type == "css" and rule.get("selector"):
                        self.rules_cache.set_rule(hostname, media_type, rule)
                    elif rule_type == "regex" and rule.get("pattern"):
                        self.rules_cache.set_rule(hostname, media_type, rule)
                        
                return valid_urls
            return []
        except Exception as exc:
            print(f"[LLMMediaExtractor] Failed to extract media URLs via LLM: {exc}")
            return []

    def _extract_json_block(self, text: str) -> str:
        """
        健壮地从响应中抓取 JSON (包含列表或字典)的边界
        """
        markdown_pattern = r"```(?:json)?\s*([\s\S]*?)```"
        match = re.search(markdown_pattern, text)
        if match:
            return match.group(1).strip()
            
        start_obj = text.find('{')
        end_obj = text.rfind('}')
        
        start_list = text.find('[')
        end_list = text.rfind(']')
        
        if start_obj != -1 and (start_list == -1 or start_obj < start_list):
            if end_obj != -1 and end_obj > start_obj:
                return text[start_obj:end_obj+1].strip()
                
        if start_list != -1 and end_list != -1 and end_list > start_list:
            return text[start_list:end_list+1].strip()
            
        return text.strip()
