import os
import urllib.parse
from bs4 import BeautifulSoup
import lxml.html
from urllib.parse import urljoin

class DeclarativeExtractor:
    """
    声明式 DOM 元素和 URL 提取器。
    支持以 XPath 和 CSS 选择器规则动态匹配 DOM，并提取相应的媒体链接属性。
    """
    def __init__(self, rules: list):
        self.rules = rules or []

    def extract(self, base_url: str, html: str) -> list:
        """
        根据规则提取并返回绝对 URL 列表。
        如果没有匹配对应域名的规则，返回空列表，以便调用者平滑退回到默认策略。
        """
        if not html:
            return []

        # 提取当前主页面的域名
        parsed_base = urllib.parse.urlparse(base_url)
        domain = parsed_base.netloc.lower()

        # 过滤出匹配当前域名（或其子域名，或无域名限制的全局规则）的声明式规则
        matched_rules = []
        for rule in self.rules:
            rule_domain = rule.get("domain")
            if not rule_domain:
                matched_rules.append(rule)
            elif domain == rule_domain.lower() or domain.endswith("." + rule_domain.lower()):
                matched_rules.append(rule)

        if not matched_rules:
            return []

        extracted_urls = []
        soup = None
        tree = None

        for rule in matched_rules:
            rule_type = rule.get("type", "css").lower()
            expression = rule.get("expression")
            url_attr = rule.get("url_attr", "src")

            if not expression:
                continue

            if rule_type == "xpath":
                if tree is None:
                    try:
                        tree = lxml.html.fromstring(html.encode("utf-8"))
                    except Exception as e:
                        print(f"[DeclarativeExtractor] lxml parsing failed: {e}")
                        continue
                try:
                    nodes = tree.xpath(expression)
                    for node in nodes:
                        if isinstance(node, str):
                            url = node.strip()
                        elif hasattr(node, "get"):
                            # 优先获取用户配置的 url_attr，如获取不到则依次尝试 src, href, data-src, data-original
                            url = node.get(url_attr)
                            if not url:
                                for attr in [url_attr, "src", "href", "data-src", "data-original"]:
                                    url = node.get(attr)
                                    if url:
                                        break
                        else:
                            continue

                        if url:
                            full_url = urljoin(base_url, url.strip())
                            extracted_urls.append(full_url)
                except Exception as xpath_err:
                    print(f"[DeclarativeExtractor] XPath extraction failed for expression '{expression}': {xpath_err}")

            elif rule_type == "css":
                if soup is None:
                    soup = BeautifulSoup(html, "html.parser")
                try:
                    nodes = soup.select(expression)
                    for node in nodes:
                        url = node.get(url_attr)
                        if not url:
                            for attr in [url_attr, "src", "href", "data-src", "data-original"]:
                                url = node.get(attr)
                                if url:
                                    break
                        if url:
                            full_url = urljoin(base_url, url.strip())
                            extracted_urls.append(full_url)
                except Exception as css_err:
                    print(f"[DeclarativeExtractor] CSS selector extraction failed for expression '{expression}': {css_err}")

        # 去重并保持原始提取顺序
        seen = set()
        unique_urls = []
        for url in extracted_urls:
            parsed = urllib.parse.urlparse(url)
            if parsed.scheme in ("http", "https") and url not in seen:
                seen.add(url)
                unique_urls.append(url)

        return unique_urls
