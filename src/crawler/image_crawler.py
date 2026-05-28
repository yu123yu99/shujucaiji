import os
import time
import requests
import hashlib
from bs4 import BeautifulSoup
from urllib.parse import urljoin, urlparse
from typing import List
from src.config.config_manager import ConfigManager
from src.crawler.base_crawler import BaseCrawler

class GeneralImageCrawler(BaseCrawler):
    """
    通用网页图片爬虫。
    从给定的网页URL中提取所有 <img> 标签的图片，并下载到本地。
    所有网络请求参数、超时、延迟等均从 ConfigManager 中读取。
    """
    
    def __init__(self, config_manager: ConfigManager):
        self.config = config_manager
        self.headers = self.config.get("crawler.headers", {})
        self.timeout = self.config.get("crawler.timeout_seconds", 15)
        self.delay = self.config.get("crawler.delay_seconds", 1.0)
        self.max_retries = self.config.get("crawler.max_retries", 3)
        self.retry_backoff_factor = self.config.get("crawler.retry_backoff_factor", 2.0)
        self.retry_initial_delay = self.config.get("crawler.retry_initial_delay", 1.0)
        
        # 允许的图片扩展名，从全局配置动态读取，消除硬编码
        self.allowed_extensions = set(self.config.get("crawler.allowed_image_extensions", ['.jpg', '.jpeg', '.png', '.webp', '.bmp']))

    def crawl(self, url: str, save_dir: str = None) -> List[str]:
        if not save_dir:
            save_dir = self.config.get("storage.raw_data_dir", "data/raw")
            
        os.makedirs(save_dir, exist_ok=True)
        saved_paths = []
        
        # 1. 获取网页内容
        html_content = self._fetch_html(url)
        if not html_content:
            return saved_paths

        # 2. 解析网页中的图片链接
        img_urls = self._extract_image_urls(url, html_content)
        
        # 3. 下载并保存图片
        for i, img_url in enumerate(img_urls):
            # 遵守延迟配置，防止对目标服务器造成过大压力
            if i > 0 and self.delay > 0:
                time.sleep(self.delay)
                
            local_path = self._download_image(img_url, save_dir)
            if local_path:
                saved_paths.append(local_path)
                
        return saved_paths

    def _fetch_html(self, url: str) -> str:
        for attempt in range(self.max_retries):
            try:
                response = requests.get(url, headers=self.headers, timeout=self.timeout)
                if response.status_code == 200:
                    return response.text
                print(f"Failed to fetch {url}, status code: {response.status_code}")
            except requests.RequestException as e:
                print(f"Attempt {attempt + 1} failed for {url}: {e}")
                if attempt < self.max_retries - 1:
                    sleep_time = self.retry_initial_delay * (self.retry_backoff_factor ** attempt)
                    time.sleep(sleep_time)
        return ""

    def _extract_image_urls(self, base_url: str, html: str) -> List[str]:
        soup = BeautifulSoup(html, 'html.parser')
        img_urls = set()
        
        for img in soup.find_all('img'):
            # 处理可能的各种图片链接属性
            src = img.get('src') or img.get('data-src') or img.get('data-original-src')
            if not src:
                continue
                
            # 转换为绝对路径
            full_url = urljoin(base_url, src)
            
            # 过滤只保留合规的 HTTP(S) 链接
            parsed = urlparse(full_url)
            if parsed.scheme in ('http', 'https'):
                img_urls.add(full_url)
                
        return list(img_urls)

    def _download_image(self, img_url: str, save_dir: str) -> str:
        # 获取文件扩展名，默认为 .jpg
        parsed_url = urlparse(img_url)
        _, ext = os.path.splitext(parsed_url.path)
        ext = ext.lower()
        if ext not in self.allowed_extensions:
            ext = ".jpg"  # 缺省扩展名
            
        # 生成唯一的文件名，防止冲突
        url_hash = hashlib.md5(img_url.encode('utf-8')).hexdigest()
        filename = f"img_{url_hash}{ext}"
        local_path = os.path.join(save_dir, filename)
        
        # 如果文件已存在，直接返回（去重）
        if os.path.exists(local_path):
            return local_path

        # 开始下载
        for attempt in range(self.max_retries):
            try:
                response = requests.get(img_url, headers=self.headers, timeout=self.timeout, stream=True)
                if response.status_code == 200:
                    chunk_size = int(self.config.get("crawler.download_chunk_size", 8192))
                    with open(local_path, 'wb') as f:
                        for chunk in response.iter_content(chunk_size=chunk_size):
                            f.write(chunk)
                    return local_path
            except requests.RequestException:
                if attempt < self.max_retries - 1:
                    sleep_time = self.retry_initial_delay * (self.retry_backoff_factor ** attempt)
                    time.sleep(sleep_time)
                    
        # 下载失败，清理可能生成的半成品文件
        if os.path.exists(local_path):
            try:
                os.remove(local_path)
            except OSError:
                pass
        return ""
