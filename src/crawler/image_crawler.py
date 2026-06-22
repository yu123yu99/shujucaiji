import os
import time
import requests
import hashlib
from bs4 import BeautifulSoup
from urllib.parse import urljoin, urlparse
from typing import List
from src.config.config_manager import ConfigManager
from src.crawler.base_crawler import BaseCrawler
from src.crawler.browser_probe_diagnostics import (
    BrowserCandidateSet,
    browser_probe_not_used,
    browser_probe_unavailable,
    build_browser_probe_diagnostics,
)
from src.crawler.browser_renderer import BrowserRendererError, PlaywrightBrowserRenderer
from src.crawler.browser_embedded_media import EmbeddedImageStore
from src.crawler.crawl_execution import execute_crawl_strategy
from src.crawler.failure_diagnostics import CrawlFailureTracker, refine_crawl_outcome
from src.crawler.media_url_extractor import (
    collect_attr_urls,
    collect_css_urls,
    collect_embedded_media_urls,
    collect_srcset_urls,
    collect_structured_media_urls,
    filter_urls_by_extensions,
    to_http_url,
    unique_preserving_order,
)
from src.crawler.robots_policy import RobotsComplianceChecker
from src.crawler.provenance import build_crawl_asset, summarize_crawl_assets
from src.crawler.pagination import PaginationNavigator
from src.crawler.request_credentials import apply_request_credentials
from src.crawler.media_request_context import apply_media_referer
from src.security.http_client import SafeHttpClient, iter_content_limited, read_text_limited
from src.processor.quality_filter import ImageQualityFilter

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
        self.failure_tracker = CrawlFailureTracker()
        self.max_html_bytes = int(self.config.get("crawler.security.max_html_bytes"))
        self.max_image_bytes = int(self.config.get("crawler.security.max_image_bytes"))
        self._download_metadata_by_url = {}
        self.max_images_to_download = int(self.config.get("crawler.max_images_to_download", 50))
        self.quality_filter = ImageQualityFilter(self.config)
        self.embedded_image_store = EmbeddedImageStore(
            self.config,
            quality_checker=self._check_image_quality,
        )
        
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
        self._last_crawl_assets = []
        self._last_browser_diagnostics = browser_probe_not_used(
            self._browser_fallback_enabled()
        )
        saved_paths = []
        seen_media_urls = set()
        
        navigator = PaginationNavigator(
            self.config,
            self._fetch_html,
            self.robots_checker,
            self._delay_with_jitter,
        )

        for page_url, html_content in navigator.iter_pages(url):
            for img_url in self._extract_image_urls(page_url, html_content):
                if img_url in seen_media_urls:
                    continue
                if len(saved_paths) >= self.max_images_to_download:
                    break
                if seen_media_urls:
                    self._delay_with_jitter()
                seen_media_urls.add(img_url)
                
                local_path = self._download_image(
                    img_url,
                    save_dir,
                    source_page_url=page_url,
                )
                if local_path:
                    if local_path not in saved_paths:
                        saved_paths.append(local_path)
                    asset = build_crawl_asset(
                        media_type="image",
                        source_page_url=page_url,
                        source_url=img_url,
                        local_path=local_path,
                        discovery_stage="static",
                    )
                    asset.update(self._download_metadata_by_url.get(img_url, {}))
                    self._last_crawl_assets.append(asset)
            if len(saved_paths) >= self.max_images_to_download:
                break
                
        self._last_pagination_diagnostics = navigator.diagnostics()
        return saved_paths

    def _browser_fallback_enabled(self) -> bool:
        return bool(self.config.get("crawler.browser_fallback.enabled", False))

    def _crawl_browser_candidates(self, url: str, save_dir: str = None) -> List[str]:
        if not self._browser_fallback_enabled():
            return []
        if not save_dir:
            save_dir = self.config.get("storage.raw_data_dir", "data/raw")

        rendered = self.browser_renderer.render(url)
        dom_candidates = self._extract_image_urls(url, rendered.get("html", ""))
        sniffed_candidates = (rendered.get("media_urls") or {}).get("image", [])
        resource_candidates = filter_urls_by_extensions(
            rendered.get("resource_urls", []),
            self.allowed_extensions,
        )
        candidate_set = BrowserCandidateSet(
            dom_candidates=dom_candidates,
            sniffed_media_candidates=sniffed_candidates,
            resource_candidates=resource_candidates,
            resource_urls=rendered.get("resource_urls", []),
        )
        self._last_browser_diagnostics = build_browser_probe_diagnostics(
            candidate_set,
            preview_limit=int(
                self.config.get("crawler.browser_fallback.candidate_preview_limit", 8)
            ),
        )
        embedded_images = rendered.get("embedded_images", []) or []
        self._last_browser_diagnostics["embedded_image_count"] = len(
            embedded_images
        )
        self._last_browser_diagnostics["sniffed_body_count"] = int(
            rendered.get("sniffed_body_count") or 0
        )
        self._last_browser_diagnostics["skipped_oversize_body_count"] = int(
            rendered.get("skipped_oversize_body_count") or 0
        )
        candidates = candidate_set.combined_candidates()

        saved_paths = []
        self._last_crawl_assets = []
        max_candidate_attempts = int(
            self.config.get("crawler.browser_fallback.max_candidate_attempts")
        )
        for embedded_image in embedded_images:
            if len(saved_paths) >= self.max_images_to_download:
                break
            if not isinstance(embedded_image, dict):
                continue
            saved = self.embedded_image_store.save(
                str(embedded_image.get("data_url") or ""),
                save_dir,
                source_page_url=url,
            )
            if not saved.path:
                if saved.reason_code == "quality_filtered":
                    self.failure_tracker.record_quality_filtered(url)
                elif saved.reason_code:
                    self.failure_tracker.record(
                        saved.reason_code,
                        stage="browser_embedded_image",
                        message="Embedded browser image could not be saved.",
                        source_url=url,
                    )
                continue
            if saved.path not in saved_paths:
                saved_paths.append(saved.path)
            self._last_crawl_assets.append(
                build_crawl_asset(
                    media_type="image",
                    source_page_url=url,
                    source_url=saved.source_url,
                    local_path=saved.path,
                    discovery_stage="browser_embedded",
                )
            )
        for index, image_url in enumerate(unique_preserving_order(candidates)):
            if (
                index >= max_candidate_attempts
                or len(saved_paths) >= self.max_images_to_download
            ):
                break
            if index > 0:
                self._delay_with_jitter()
            local_path = self._download_image(
                image_url,
                save_dir,
                source_page_url=url,
            )
            if local_path:
                if local_path not in saved_paths:
                    saved_paths.append(local_path)
                asset = build_crawl_asset(
                    media_type="image",
                    source_page_url=url,
                    source_url=image_url,
                    local_path=local_path,
                    discovery_stage="browser",
                )
                asset.update(self._download_metadata_by_url.get(image_url, {}))
                self._last_crawl_assets.append(asset)
        return saved_paths

    def crawl_with_diagnostics(self, url: str, save_dir: str = None) -> dict:
        self.failure_tracker.reset()
        robots_result = self.robots_checker.evaluate(url)
        if not robots_result.get("allowed"):
            self.failure_tracker.record(
                "robots_disallowed",
                stage=robots_result.get("stage", "robots"),
                message=robots_result.get("message") or "robots.txt disallows this path",
                source_url=url,
            )
            return {
                "saved_paths": [],
                "assets": [],
                "diagnostics": {
                    "status": "blocked",
                    "stage": robots_result.get("stage", "robots"),
                    "message": robots_result.get("message"),
                    "robots_allowed": False,
                    "robots_url": robots_result.get("robots_url"),
                    **self.failure_tracker.build(status="blocked"),
                },
            }

        def static_attempt():
            try:
                return self.crawl(url, save_dir)
            except Exception as exc:
                self.failure_tracker.record_exception(
                    exc,
                    stage="request",
                    source_url=url,
                )
                self._last_crawl_assets = []
                self._last_pagination_diagnostics = {
                    "pagination_enabled": False,
                    "pages_visited": 0,
                    "page_urls": [],
                    "pagination_blocked_count": 0,
                }
                raise

        execution = execute_crawl_strategy(
            static_attempt=static_attempt,
            browser_attempt=lambda: self._crawl_browser_candidates(url, save_dir),
            browser_enabled=self._browser_fallback_enabled(),
            prefer_browser=bool(
                self.config.get("crawler.browser_fallback.prefer_browser", False)
            ),
            browser_error_type=BrowserRendererError,
        )
        saved_paths = execution.saved_paths
        crawl_error = execution.static_error
        browser_error = execution.browser_error
        browser_fallback_used = execution.browser_attempted
        if browser_error:
            self.failure_tracker.record_message(
                browser_error,
                stage="browser",
                source_url=url,
            )
            self._last_browser_diagnostics = browser_probe_unavailable(browser_error)
        if saved_paths:
            status = "success"
            message = f"Downloaded {len(saved_paths)} image asset(s)."
            stage = execution.successful_stage or "download"
        else:
            if crawl_error:
                status = "error"
                message = (
                    f"{crawl_error}; Browser fallback failed: {browser_error}"
                    if browser_error
                    else crawl_error
                )
                stage = "browser" if browser_error else "request"
            else:
                status = "empty"
                message = browser_error or "No downloadable image assets were found in the static page response."
                stage = "browser" if browser_error else "extract"

        assets = list(getattr(self, "_last_crawl_assets", []))
        browser_probe = getattr(
            self,
            "_last_browser_diagnostics",
            browser_probe_not_used(self._browser_fallback_enabled()),
        )
        pagination_diagnostics = getattr(
            self,
            "_last_pagination_diagnostics",
            {
                "pagination_enabled": False,
                "pages_visited": 0,
                "page_urls": [],
                "pagination_blocked_count": 0,
            },
        )
        failure_diagnostics = self.failure_tracker.build(status=status)
        refined_outcome = refine_crawl_outcome(
            status=status,
            stage=stage,
            message=message,
            failure_diagnostics=failure_diagnostics,
        )
        status = refined_outcome["status"]
        stage = refined_outcome["stage"]
        message = refined_outcome["message"]
        return {
            "saved_paths": saved_paths,
            "assets": assets,
            "diagnostics": {
                "status": status,
                "stage": stage,
                "message": message,
                "robots_allowed": bool(robots_result.get("robots_allowed", True)),
                "robots_url": robots_result.get("robots_url"),
                "saved_count": len(saved_paths),
                "browser_fallback_used": browser_fallback_used,
                "browser_probe": browser_probe,
                "duplicate_content_count": sum(
                    1 for asset in assets if asset.get("duplicate_content")
                ),
                **pagination_diagnostics,
                **summarize_crawl_assets(assets),
                **failure_diagnostics,
            },
        }

    def _inject_cookies_into_headers(self, url: str, headers: dict):
        if (
            self.config.get("crawler.request_headers")
            or self.config.get("crawler.request_cookies") is not None
            or self.config.get("crawler.request_storage_state")
        ):
            apply_request_credentials(self.config, url, headers)
            return

        cookies_list = []
        parsed_url = urlparse(url)
        domain = parsed_url.netloc

        req_cookies = self.config.get("crawler.request_cookies")
        if req_cookies:
            if isinstance(req_cookies, dict):
                for k, v in req_cookies.items():
                    cookies_list.append(f"{k}={v}")
            elif isinstance(req_cookies, list):
                for c in req_cookies:
                    if isinstance(c, dict) and "name" in c and "value" in c:
                        cookies_list.append(f"{c['name']}={c['value']}")
        else:
            global_cookies = self.config.get("crawler.cookies", {})
            matched_rules = []
            for conf_domain, rules in global_cookies.items():
                if domain == conf_domain or domain.endswith("." + conf_domain):
                    matched_rules = rules
                    break

            if matched_rules and isinstance(matched_rules, list):
                for c in matched_rules:
                    if isinstance(c, dict) and "name" in c and "value" in c:
                        cookies_list.append(f"{c['name']}={c['value']}")

        if cookies_list:
            headers["Cookie"] = "; ".join(cookies_list)

    def _get_dom_filtered_soup_nodes(self, base_url: str, html: str, media_type: str) -> list:
        soup = BeautifulSoup(html, 'html.parser')
        parsed_url = urlparse(base_url)
        domain = parsed_url.netloc

        req_selectors = self.config.get("crawler.request_dom_selectors")
        if req_selectors is not None:
            selectors = req_selectors
        else:
            global_dom_filters = self.config.get("crawler.dom_filters", {})
            matched_config = None
            for conf_domain, rules in global_dom_filters.items():
                if domain == conf_domain or domain.endswith("." + conf_domain):
                    matched_config = rules
                    break

            if not matched_config:
                matched_config = global_dom_filters.get("default", {})

            if media_type == "image":
                selectors = matched_config.get("image_selectors", [])
            elif media_type == "video":
                selectors = matched_config.get("video_selectors", [])

        if not selectors:
            return [soup]

        matched_nodes = []
        for selector in selectors:
            elements = soup.select(selector)
            if elements:
                matched_nodes.extend(elements)

        if not matched_nodes:
            print(f"Warning: CSS Selectors {selectors} did not match any elements on {base_url}. Falling back to full page extraction.")
            return [soup]

        return matched_nodes

    def _fetch_html(self, url: str) -> str:
        import random
        for attempt in range(self.max_retries):
            try:
                headers = self._get_random_headers()
                self._inject_cookies_into_headers(url, headers)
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
                self.failure_tracker.record_http_status(
                    response.status_code,
                    stage="request",
                    source_url=url,
                )
                response.close()
                print(f"Failed to fetch {url}, status code: {response.status_code}")
            except requests.RequestException as e:
                self.failure_tracker.record_exception(
                    e,
                    stage="request",
                    source_url=url,
                )
                print(f"Attempt {attempt + 1} failed for {url}: {e}")
                if attempt < self.max_retries - 1:
                    sleep_time = self.retry_initial_delay * (self.retry_backoff_factor ** attempt)
                    # 引入 10% 随机扰动以规避重试检测
                    sleep_time = sleep_time * (0.9 + 0.2 * random.random())
                    time.sleep(sleep_time)
        return ""

    def _extract_image_urls(self, base_url: str, html: str) -> List[str]:
        nodes = self._get_dom_filtered_soup_nodes(base_url, html, "image")
        img_urls = []
        seen_img_urls = set()

        def add_image_url(url):
            if url and url not in seen_img_urls:
                seen_img_urls.add(url)
                img_urls.append(url)

        def process_img_node(img):
            src = img.get('src') or img.get('data-src') or img.get('data-original') or img.get('data-original-src')
            if src:
                full_url = urljoin(base_url, src)
                parsed = urlparse(full_url)
                if parsed.scheme in ('http', 'https'):
                    add_image_url(full_url)
            for url in collect_attr_urls(base_url, img, ("data-lazy-src",)):
                add_image_url(url)
            for url in collect_srcset_urls(
                base_url,
                img,
                ("srcset", "data-srcset", "data-lazy-srcset"),
            ):
                add_image_url(url)

        def process_background_node(element):
            for url in collect_css_urls(
                base_url,
                element,
                (
                    "style",
                    "data-bg",
                    "data-background",
                    "data-background-image",
                    "data-lazy-background",
                ),
            ):
                add_image_url(url)

        def process_video_node(video):
            for url in collect_attr_urls(base_url, video, ("poster", "data-poster")):
                add_image_url(url)

        def process_source_node(source):
            for url in collect_attr_urls(base_url, source, ("src", "data-src")):
                add_image_url(url)
            for url in collect_srcset_urls(base_url, source, ("srcset", "data-srcset")):
                add_image_url(url)

        def process_meta_node(meta):
            key = (meta.get("property") or meta.get("name") or "").lower()
            if key in {"og:image", "og:image:url", "og:image:secure_url", "twitter:image"}:
                url = to_http_url(base_url, meta.get("content"))
                if url:
                    add_image_url(url)

        def process_link_node(link):
            rel = link.get("rel") or []
            rel_values = {str(value).lower() for value in (rel if isinstance(rel, list) else [rel])}
            if "image_src" in rel_values:
                url = to_http_url(base_url, link.get("href"))
                if url:
                    add_image_url(url)

        for node in nodes:
            if node.name == 'img':
                process_img_node(node)
            elif node.name == 'source':
                process_source_node(node)
            elif node.name == 'meta':
                process_meta_node(node)
            elif node.name == 'link':
                process_link_node(node)
            elif node.name == 'video':
                process_video_node(node)
            if getattr(node, "attrs", None):
                process_background_node(node)
            for img in node.find_all('img'):
                process_img_node(img)
                process_background_node(img)
            for source in node.find_all('source'):
                process_source_node(source)
            for meta in node.find_all('meta'):
                process_meta_node(meta)
            for link in node.find_all('link'):
                process_link_node(link)
            for video in node.find_all('video'):
                process_video_node(video)
            for element in node.find_all(True):
                process_background_node(element)

        for url in collect_structured_media_urls(base_url, BeautifulSoup(html, 'html.parser'), "image"):
            add_image_url(url)
        for script in BeautifulSoup(html, 'html.parser').find_all("script"):
            for url in collect_embedded_media_urls(
                base_url,
                script.string or script.get_text("", strip=True),
                self.allowed_extensions,
            ):
                add_image_url(url)

        return img_urls


    def _download_image(
        self,
        img_url: str,
        save_dir: str,
        source_page_url: str | None = None,
    ) -> str:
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
                self._inject_cookies_into_headers(img_url, headers)
                apply_request_credentials(self.config, img_url, headers)
                apply_media_referer(
                    self.config,
                    headers,
                    source_page_url,
                    img_url,
                )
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

                    # 4. 前置数据质量初筛：尺寸、宽高比、模糊度、纯色图(信息熵)
                    if not self._check_image_quality(local_path):
                        self.failure_tracker.record_quality_filtered(img_url)
                        response.close()
                        if os.path.exists(local_path):
                            os.remove(local_path)
                        print(f"[Crawler Quality Filter] 图像前置质量检测未通过，已物理清除坏样本: {img_url}")
                        return ""

                    response.close()
                    return local_path
                self.failure_tracker.record_http_status(
                    response.status_code,
                    stage="download",
                    source_url=img_url,
                )
                response.close()
            except (requests.RequestException, ValueError) as exc:
                self.failure_tracker.record_exception(
                    exc,
                    stage="download",
                    source_url=img_url,
                )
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

    def _check_image_quality(self, local_path: str) -> bool:
        """
        前置图像质量初筛过滤。
        """
        return self.quality_filter.check_file_quality(local_path)
