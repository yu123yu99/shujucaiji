import os
import json
import re
import time
from typing import Dict, Any, List, Optional
from urllib.parse import urljoin, urlparse
from bs4 import BeautifulSoup
from src.config.config_manager import ConfigManager

class RuleEngine:
    """
    静态规则提取引擎，根据 CSS 选择器或正则表达式在 HTML 中提取 URL。
    """
    @staticmethod
    def extract(html_content: str, base_url: str, rule: Dict[str, Any]) -> List[str]:
        """
        根据给定的规则，从 HTML 源码中提取绝对多媒体链接。
        """
        if not rule or not html_content:
            return []
            
        rule_type = str(rule.get("type", "")).lower()
        extracted_urls = []
        
        try:
            if rule_type == "css":
                selector = rule.get("selector")
                attribute = rule.get("attribute", "src")
                if not selector:
                    return []
                    
                soup = BeautifulSoup(html_content, 'html.parser')
                for elem in soup.select(selector):
                    val = elem.get(attribute)
                    if not val:
                        # 兜底查找其它常见的资源属性
                        for attr in [attribute, "src", "href", "data-src", "data-original"]:
                            val = elem.get(attr)
                            if val:
                                break
                    if val:
                        abs_url = urljoin(base_url, str(val).strip())
                        extracted_urls.append(abs_url)
                        
            elif rule_type == "regex":
                pattern = rule.get("pattern")
                if not pattern:
                    return []
                    
                matches = re.findall(pattern, html_content)
                for val in matches:
                    abs_url = urljoin(base_url, str(val).strip())
                    extracted_urls.append(abs_url)
                    
        except Exception as e:
            print(f"[RuleEngine] Error executing rule {rule}: {e}")
            
        # 简单过滤，仅保留 http/https
        valid_urls = []
        for url in extracted_urls:
            parsed = urlparse(url)
            if parsed.scheme in ('http', 'https') and parsed.netloc:
                valid_urls.append(url)
                
        # 去重并保持顺序
        seen = set()
        unique_urls = []
        for url in valid_urls:
            if url not in seen:
                seen.add(url)
                unique_urls.append(url)
                
        return unique_urls


class CrawlerRulesCache:
    """
    爬虫提取规则缓存管理器。
    将通过大模型推断或学习出的提取规则缓存至本地文件，避免同域名下的后续网页重复请求大模型。
    """
    def __init__(self, config: ConfigManager):
        self.config = config
        self.enabled = bool(self.config.get("crawler.llm_extraction.rules_cache_enabled", True))
        self.cache_path = str(self.config.get("crawler.llm_extraction.rules_cache_path", "data/crawler_rules_cache.json"))
        self.ttl = int(self.config.get("crawler.llm_extraction.rules_cache_ttl_seconds", 86400))
        self._cache_data: Dict[str, Any] = {}
        self._load_cache()

    def _load_cache(self):
        if not self.enabled:
            return
        if os.path.exists(self.cache_path):
            try:
                with open(self.cache_path, "r", encoding="utf-8") as f:
                    self._cache_data = json.load(f)
            except Exception as e:
                print(f"[CrawlerRulesCache] Failed to load cache from {self.cache_path}: {e}")
                self._cache_data = {}

    def _save_cache(self):
        if not self.enabled:
            return
        try:
            # 保证父目录存在
            os.makedirs(os.path.dirname(os.path.abspath(self.cache_path)), exist_ok=True)
            with open(self.cache_path, "w", encoding="utf-8") as f:
                json.dump(self._cache_data, f, indent=2, ensure_ascii=False)
        except Exception as e:
            print(f"[CrawlerRulesCache] Failed to save cache to {self.cache_path}: {e}")

    def get_rule(self, hostname: str, media_type: str) -> Optional[Dict[str, Any]]:
        """
        获取缓存中的提取规则，若已过期则返回 None 并清除。
        """
        if not self.enabled or not hostname:
            return None
        
        domain_cache = self._cache_data.get(hostname)
        if not domain_cache:
            return None
            
        type_cache = domain_cache.get(media_type)
        if not type_cache:
            return None
            
        # 校验 TTL
        created_at = type_cache.get("created_at", 0)
        if time.time() - created_at > self.ttl:
            # 已过期，清除
            self.invalidate_rule(hostname, media_type)
            return None
            
        return type_cache.get("rule")

    def set_rule(self, hostname: str, media_type: str, rule: Dict[str, Any]):
        """
        将提取规则存入缓存并保存至本地文件。
        """
        if not self.enabled or not hostname or not rule:
            return
            
        if hostname not in self._cache_data:
            self._cache_data[hostname] = {}
            
        self._cache_data[hostname][media_type] = {
            "rule": rule,
            "created_at": time.time()
        }
        self._save_cache()

    def invalidate_rule(self, hostname: str, media_type: str):
        """
        废弃规则（通常在规则应用提取失败时调用）。
        """
        if not hostname or hostname not in self._cache_data:
            return
            
        if media_type in self._cache_data[hostname]:
            del self._cache_data[hostname][media_type]
            if not self._cache_data[hostname]:
                del self._cache_data[hostname]
            self._save_cache()
