import os
import time
import requests
import hashlib
from bs4 import BeautifulSoup
from urllib.parse import urljoin, urlparse
from typing import List
from src.config.config_manager import ConfigManager
from src.crawler.base_crawler import BaseCrawler
from src.crawler.m3u8_downloader import M3U8Downloader

class GeneralVideoCrawler(BaseCrawler):
    """
    通用网页视频爬虫
    从给定的网页URL中提取 `<video>`、`<source>` 以及带有视频文件链接的 `<a>` 标签，并下载到本地。
    所有网络请求参数、超时、延迟等均从 ConfigManager 中读取。
    支持动态代理池、随机User-Agent与带随机抖动的自适应延时。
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

    def _get_random_headers(self) -> dict:
        import random
        headers = dict(self.headers)
        ua_pool = self.config.get("crawler.ua_pool", [])
        if ua_pool:
            headers["User-Agent"] = random.choice(ua_pool)
        return headers

    def _get_random_proxy(self) -> dict:
        import random
        proxies_list = self.config.get("crawler.proxies", [])
        if not proxies_list:
            return None
        proxy = random.choice(proxies_list)
        return {
            "http": proxy,
            "https": proxy
        }

    def _delay_with_jitter(self):
        import random
        if self.delay > 0:
            # 引入 0.8 到 1.2 倍的随机抖动延迟，规避爬行特征检测
            jittered_delay = self.delay * (0.8 + 0.4 * random.random())
            time.sleep(jittered_delay)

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
            if i > 0:
                self._delay_with_jitter()
                
            local_path = self._download_video(video_url, save_dir)
            if local_path:
                saved_paths.append(local_path)
                
        return saved_paths

    def _fetch_html(self, url: str) -> str:
        import random
        for attempt in range(self.max_retries):
            try:
                headers = self._get_random_headers()
                proxies = self._get_random_proxy()
                response = requests.get(url, headers=headers, proxies=proxies, timeout=self.timeout)
                if response.status_code == 200:
                    return response.text
                print(f"Failed to fetch {url}, status code: {response.status_code}")
            except requests.RequestException as e:
                print(f"Attempt {attempt + 1} failed for {url}: {e}")
                if attempt < self.max_retries - 1:
                    sleep_time = self.retry_initial_delay * (self.retry_backoff_factor ** attempt)
                    # 引入 10% 随机扰动以规避重试检测
                    sleep_time = sleep_time * (0.9 + 0.2 * random.random())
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
        import random
        # 获取文件扩展名，默认为 .mp4
        parsed_url = urlparse(video_url)
        _, ext = os.path.splitext(parsed_url.path)
        ext = ext.lower()
        
        is_m3u8 = (ext == ".m3u8")
        target_ext = ".mp4" if is_m3u8 else ext
        
        if target_ext not in self.allowed_extensions and not is_m3u8:
            target_ext = ".mp4"  # 缺省扩展名
            
        # 生成唯一的文件名
        url_hash = hashlib.md5(video_url.encode('utf-8')).hexdigest()
        filename = f"vid_{url_hash}{target_ext}"
        local_path = os.path.join(save_dir, filename)
        
        if os.path.exists(local_path):
            return local_path

        # 引入 DBManager，根据视频的哈希文件名，检索是否在视频表中登记过以防无谓下载
        from src.db.db_manager import DBManager
        db_mgr = DBManager(self.config)
        try:
            tasks = db_mgr.get_all_video_tasks()
            for task in tasks:
                # 模糊检索文件名是否在路径中已经存在
                if filename in (task.get("video_path") or "") or filename in (task.get("processed_video_path") or ""):
                    print(f"[Crawler Deduplicate] 数据库检测到视频文件名已在任务中登记，熔断跳过视频下载: {video_url}")
                    return task.get("video_path") or task.get("processed_video_path")
        except Exception as e:
            print(f"Warning: Failed to verify video presence in database: {e}")

        # 如果是 M3U8 流，调用专用的 M3U8Downloader 进行并发分片下载与自动合并
        if is_m3u8:
            print(f"[Crawler] 检测到流媒体 M3U8 格式。即将使用多线程分片下载器: {video_url}")
            downloader = M3U8Downloader(self.config)
            return downloader.download(video_url, save_dir)

        # 下载普通整视频文件
        for attempt in range(self.max_retries):
            try:
                headers = self._get_random_headers()
                proxies = self._get_random_proxy()
                # 开启 stream=True 避免大视频将内存撑爆
                response = requests.get(video_url, headers=headers, proxies=proxies, timeout=self.timeout, stream=True)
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
                    # 引入 10% 随机扰动以规避重试检测
                    sleep_time = sleep_time * (0.9 + 0.2 * random.random())
                    time.sleep(sleep_time)
                    
        if os.path.exists(local_path):
            try:
                os.remove(local_path)
            except OSError:
                pass
        return ""
