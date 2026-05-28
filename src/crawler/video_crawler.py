import os
import time
import requests
import hashlib
from bs4 import BeautifulSoup
from urllib.parse import urljoin, urlparse
from typing import List
from src.config.config_manager import ConfigManager
from src.crawler.base_crawler import BaseCrawler

class GeneralVideoCrawler(BaseCrawler):
    """
    通用网页视频爬虫。
    从给定的网页URL中提取 `<video>`、`<source>` 以及带有视频文件链接的 `<a>` 标签，并下载到本地。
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
        
        # 允许的视频扩展名，从配置动态读取，消除硬编码
        self.allowed_extensions = set(self.config.get("crawler.allowed_video_extensions", ['.mp4', '.webm', '.avi', '.mov', '.mkv', '.ogg']))

    def crawl(self, url: str, save_dir: str = None) -> List[str]:
        if not save_dir:
            save_dir = self.config.get("storage.raw_data_dir", "data/raw")
            
        os.makedirs(save_dir, exist_ok=True)
        saved_paths = []
        
        # 1. 获取网页内容
        html_content = self._fetch_html(url)
        if not html_content:
            return saved_paths

        # 2. 解析网页中的视频链接
        video_urls = self._extract_video_urls(url, html_content)
        
        # 为了防止下载过多超大视频造成阻塞，限制每次爬取视频文件数，参数从全局配置读取，消除硬编码
        max_videos_to_download = int(self.config.get("crawler.max_videos_to_download", 5))
        video_urls = video_urls[:max_videos_to_download]
        
        # 3. 下载并保存视频
        for i, video_url in enumerate(video_urls):
            if i > 0 and self.delay > 0:
                time.sleep(self.delay)
                
            local_path = self._download_video(video_url, save_dir)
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

    def _extract_video_urls(self, base_url: str, html: str) -> List[str]:
        soup = BeautifulSoup(html, 'html.parser')
        video_urls = set()
        
        # 1) 解析 <video> 标签的 src
        for video in soup.find_all('video'):
            src = video.get('src')
            if src:
                full_url = urljoin(base_url, src)
                parsed = urlparse(full_url)
                if parsed.scheme in ('http', 'https'):
                    video_urls.add(full_url)
                    
        # 2) 解析 <source> 标签的 src
        for source in soup.find_all('source'):
            src = source.get('src')
            if src:
                full_url = urljoin(base_url, src)
                parsed = urlparse(full_url)
                if parsed.scheme in ('http', 'https'):
                    # 检查扩展名是否合适，或者 type 是否为 video/*
                    _, ext = os.path.splitext(parsed.path)
                    type_attr = source.get('type', '')
                    if ext.lower() in self.allowed_extensions or 'video' in type_attr.lower():
                        video_urls.add(full_url)
                        
        # 3) 解析 <a> 标签中直接指向视频文件的链接
        for a in soup.find_all('a'):
            href = a.get('href')
            if href:
                full_url = urljoin(base_url, href)
                parsed = urlparse(full_url)
                if parsed.scheme in ('http', 'https'):
                    _, ext = os.path.splitext(parsed.path)
                    if ext.lower() in self.allowed_extensions:
                        video_urls.add(full_url)
                        
        return list(video_urls)

    def _download_video(self, video_url: str, save_dir: str) -> str:
        # 获取文件扩展名，默认为 .mp4
        parsed_url = urlparse(video_url)
        _, ext = os.path.splitext(parsed_url.path)
        ext = ext.lower()
        if ext not in self.allowed_extensions:
            ext = ".mp4"  # 缺省扩展名
            
        # 生成唯一的文件名
        url_hash = hashlib.md5(video_url.encode('utf-8')).hexdigest()
        filename = f"vid_{url_hash}{ext}"
        local_path = os.path.join(save_dir, filename)
        
        if os.path.exists(local_path):
            return local_path

        # 下载视频
        for attempt in range(self.max_retries):
            try:
                # 开启 stream=True 避免大视频将内存撑爆
                response = requests.get(video_url, headers=self.headers, timeout=self.timeout, stream=True)
                if response.status_code == 200:
                    chunk_size = int(self.config.get("crawler.video_download_chunk_size", 1048576))
                    with open(local_path, 'wb') as f:
                        for chunk in response.iter_content(chunk_size=chunk_size):  # 默认 1MB chunk
                            if chunk:
                                f.write(chunk)
                    return local_path
            except requests.RequestException:
                if attempt < self.max_retries - 1:
                    sleep_time = self.retry_initial_delay * (self.retry_backoff_factor ** attempt)
                    time.sleep(sleep_time)
                    
        if os.path.exists(local_path):
            try:
                os.remove(local_path)
            except OSError:
                pass
        return ""
