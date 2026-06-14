import os
import time
import requests
import hashlib
from bs4 import BeautifulSoup
from urllib.parse import urljoin, urlparse
from typing import List
from src.config.config_manager import ConfigManager
from src.crawler.base_crawler import BaseCrawler
from src.crawler.browser_renderer import BrowserRendererUnavailable, PlaywrightBrowserRenderer
from src.crawler.media_url_extractor import (
    collect_attr_urls,
    collect_srcset_urls,
    filter_urls_by_extensions,
    to_http_url,
    unique_preserving_order,
)
from src.crawler.robots_policy import RobotsComplianceChecker
from src.security.http_client import SafeHttpClient, iter_content_limited, read_text_limited

class GeneralImageCrawler(BaseCrawler):
    """
    通用网页图片爬虫。
    从给定的网页URL中提取所有 <img> 标签的图片，并下载到本地。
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
        self.http_client = SafeHttpClient(self.config)
        self.robots_checker = RobotsComplianceChecker(self.config, self.http_client)
        self.browser_renderer = PlaywrightBrowserRenderer(self.config)
        self.max_html_bytes = int(self.config.get("crawler.security.max_html_bytes"))
        self.max_image_bytes = int(self.config.get("crawler.security.max_image_bytes"))
        
        # 允许的图片扩展名，从全局配置动态读取，消除硬编码
        self.allowed_extensions = set(self.config.get("crawler.allowed_image_extensions", ['.jpg', '.jpeg', '.png', '.webp', '.bmp']))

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

        # 2. 解析网页中的图片链接
        img_urls = self._extract_image_urls(url, html_content)
        
        # 3. 下载并保存图片
        for i, img_url in enumerate(img_urls):
            # 遵守自适应抖动延迟配置，防止对目标服务器造成过大压力
            if i > 0:
                self._delay_with_jitter()
                
            local_path = self._download_image(img_url, save_dir)
            if local_path:
                saved_paths.append(local_path)
                
        return saved_paths

    def _browser_fallback_enabled(self) -> bool:
        return bool(self.config.get("crawler.browser_fallback.enabled", False))

    def _crawl_browser_candidates(self, url: str, save_dir: str = None) -> List[str]:
        if not self._browser_fallback_enabled():
            return []
        if not save_dir:
            save_dir = self.config.get("storage.raw_data_dir", "data/raw")

        rendered = self.browser_renderer.render(url)
        candidates = []
        candidates.extend(self._extract_image_urls(url, rendered.get("html", "")))
        candidates.extend(filter_urls_by_extensions(
            rendered.get("resource_urls", []),
            self.allowed_extensions,
        ))

        saved_paths = []
        for index, image_url in enumerate(unique_preserving_order(candidates)):
            if index > 0:
                self._delay_with_jitter()
            local_path = self._download_image(image_url, save_dir)
            if local_path:
                saved_paths.append(local_path)
        return saved_paths

    def crawl_with_diagnostics(self, url: str, save_dir: str = None) -> dict:
        robots_result = self.robots_checker.evaluate(url)
        if not robots_result.get("allowed"):
            return {
                "saved_paths": [],
                "diagnostics": {
                    "status": "blocked",
                    "stage": robots_result.get("stage", "robots"),
                    "message": robots_result.get("message"),
                    "robots_allowed": False,
                    "robots_url": robots_result.get("robots_url"),
                },
            }

        saved_paths = self.crawl(url, save_dir)
        browser_fallback_used = False
        browser_error = None
        if not saved_paths and self._browser_fallback_enabled():
            try:
                saved_paths = self._crawl_browser_candidates(url, save_dir)
                browser_fallback_used = True
            except BrowserRendererUnavailable as exc:
                browser_error = str(exc)
        if saved_paths:
            status = "success"
            message = f"Downloaded {len(saved_paths)} image asset(s)."
            stage = "browser" if browser_fallback_used else "download"
        else:
            status = "empty"
            message = browser_error or "No downloadable image assets were found in the static page response."
            stage = "browser" if browser_error else "extract"

        return {
            "saved_paths": saved_paths,
            "diagnostics": {
                "status": status,
                "stage": stage,
                "message": message,
                "robots_allowed": bool(robots_result.get("robots_allowed", True)),
                "robots_url": robots_result.get("robots_url"),
                "saved_count": len(saved_paths),
                "browser_fallback_used": browser_fallback_used,
            },
        }

    def _fetch_html(self, url: str) -> str:
        import random
        for attempt in range(self.max_retries):
            try:
                headers = self._get_random_headers()
                proxies = self._get_random_proxy()
                response = self.http_client.get(
                    url,
                    headers=headers,
                    proxies=proxies,
                    timeout=self.timeout,
                    stream=True,
                )
                if response.status_code == 200:
                    try:
                        return read_text_limited(
                            response,
                            chunk_size=int(self.config.get("crawler.download_chunk_size")),
                            max_bytes=self.max_html_bytes,
                        )
                    finally:
                        response.close()
                print(f"Failed to fetch {url}, status code: {response.status_code}")
            except requests.RequestException as e:
                print(f"Attempt {attempt + 1} failed for {url}: {e}")
                if attempt < self.max_retries - 1:
                    sleep_time = self.retry_initial_delay * (self.retry_backoff_factor ** attempt)
                    # 引入 10% 随机扰动以规避重试检测
                    sleep_time = sleep_time * (0.9 + 0.2 * random.random())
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
                
        for img in soup.find_all('img'):
            for url in collect_attr_urls(base_url, img, ("data-lazy-src",)):
                img_urls.add(url)
            for url in collect_srcset_urls(
                base_url,
                img,
                ("srcset", "data-srcset", "data-lazy-srcset"),
            ):
                img_urls.add(url)

        for source in soup.find_all('source'):
            for url in collect_attr_urls(base_url, source, ("src", "data-src")):
                img_urls.add(url)
            for url in collect_srcset_urls(base_url, source, ("srcset", "data-srcset")):
                img_urls.add(url)

        for meta in soup.find_all('meta'):
            key = (meta.get("property") or meta.get("name") or "").lower()
            if key in {"og:image", "og:image:url", "og:image:secure_url", "twitter:image"}:
                url = to_http_url(base_url, meta.get("content"))
                if url:
                    img_urls.add(url)

        for link in soup.find_all('link'):
            rel = link.get("rel") or []
            rel_values = {str(value).lower() for value in (rel if isinstance(rel, list) else [rel])}
            if "image_src" in rel_values:
                url = to_http_url(base_url, link.get("href"))
                if url:
                    img_urls.add(url)

        return unique_preserving_order(img_urls)

    def _download_image(self, img_url: str, save_dir: str) -> str:
        import random
        import numpy as np
        import cv2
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

        # 引入全局 DBManager 校验哈希，防范无谓的大图下载
        from src.db.db_manager import DBManager
        db_mgr = DBManager(self.config)
        
        # 相似度在 90% 以上对应汉明距离 <= 6
        similarity_threshold = float(self.config.get("active_learning.similarity_filter_threshold", 0.90))
        max_dist = int(64 * (1.0 - similarity_threshold))
        
        pre_download_bytes = int(self.config.get("crawler.pre_download_bytes", 65536)) # 默认 64KB
        
        def local_compute_ahash(image: np.ndarray) -> str:
            if len(image.shape) == 3:
                gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
            else:
                gray = image
            resized = cv2.resize(gray, (8, 8), interpolation=cv2.INTER_AREA)
            avg = resized.mean()
            hash_bits = (resized > avg).astype(int).flatten()
            hex_str = ""
            for idx in range(0, 64, 4):
                nibble = hash_bits[idx:idx+4]
                val = sum(b * (2 ** (3 - j)) for j, b in enumerate(nibble))
                hex_str += hex(val)[2:]
            return hex_str

        # 开始下载
        for attempt in range(self.max_retries):
            try:
                headers = self._get_random_headers()
                proxies = self._get_random_proxy()
                
                # 开启 stream=True 进行流式下载，支持部分读取熔断
                response = self.http_client.get(
                    img_url,
                    headers=headers,
                    proxies=proxies,
                    timeout=self.timeout,
                    stream=True,
                )
                if response.status_code == 200:
                    chunk_size = int(self.config.get("crawler.download_chunk_size", 8192))
                    
                    # 1. 预读取首部前置字节用于快速解码去重
                    pre_data = bytearray()
                    response_iterator = iter_content_limited(
                        response,
                        chunk_size=chunk_size,
                        max_bytes=self.max_image_bytes,
                    )
                    
                    for chunk in response_iterator:
                        pre_data.extend(chunk)
                        if len(pre_data) >= pre_download_bytes:
                            break
                            
                    # 尝试用 cv2 解码这一小段字节流
                    is_duplicate = False
                    try:
                        nparr = np.frombuffer(pre_data, np.uint8)
                        img = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
                        if img is not None:
                            curr_hash = local_compute_ahash(img)
                            if db_mgr.bk_tree:
                                matches = db_mgr.bk_tree.search(curr_hash, max_dist)
                                if matches:
                                    is_duplicate = True
                                    print(f"[Crawler Deduplicate] 预检特征哈希碰撞，熔断跳过重复图片下载: {img_url}")
                    except Exception:
                        pass
                        
                    if is_duplicate:
                        response.close()
                        return ""
                        
                    # 2. 前置校验未重复，继续将剩余的数据流合并写入本地文件
                    with open(local_path, 'wb') as f:
                        f.write(pre_data)
                        for chunk in response_iterator:
                            f.write(chunk)
                            
                    # 3. 降级兜底去重：对于由于头部不全而无法预解码的图片，下载完后完整计算并校验
                    if db_mgr.bk_tree:
                        try:
                            img = cv2.imread(local_path)
                            if img is not None:
                                curr_hash = local_compute_ahash(img)
                                matches = db_mgr.bk_tree.search(curr_hash, max_dist)
                                if matches:
                                    response.close()
                                    if os.path.exists(local_path):
                                        os.remove(local_path)
                                    print(f"[Crawler Deduplicate] 完整下载后特征哈希校验重复，已物理清除文件: {img_url}")
                                    return ""
                        except Exception:
                            pass
                            
                    response.close()
                    return local_path
            except (requests.RequestException, ValueError):
                if attempt < self.max_retries - 1:
                    sleep_time = self.retry_initial_delay * (self.retry_backoff_factor ** attempt)
                    sleep_time = sleep_time * (0.9 + 0.2 * random.random())
                    time.sleep(sleep_time)
                    
        # 下载失败，清理垃圾残留
        if os.path.exists(local_path):
            try:
                os.remove(local_path)
            except OSError:
                pass
        return ""
