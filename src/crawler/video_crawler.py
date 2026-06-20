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
from src.crawler.browser_renderer import BrowserRendererUnavailable, PlaywrightBrowserRenderer
from src.crawler.content_hash_index import ContentHashIndex
from src.crawler.dash_downloader import DASHDownloader
from src.crawler.m3u8_downloader import M3U8Downloader
from src.crawler.media_url_extractor import (
    collect_attr_urls,
    collect_embedded_media_urls,
    collect_structured_media_urls,
    filter_urls_by_extensions,
    to_http_url,
    unique_preserving_order,
)
from src.crawler.pagination import PaginationNavigator
from src.crawler.provenance import build_crawl_asset, summarize_crawl_assets
from src.crawler.robots_policy import RobotsComplianceChecker
from src.crawler.request_credentials import apply_request_credentials
from src.security.http_client import SafeHttpClient, iter_content_limited, read_text_limited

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
        self.http_client = SafeHttpClient(self.config)
        self.robots_checker = RobotsComplianceChecker(self.config, self.http_client)
        self.browser_renderer = PlaywrightBrowserRenderer(self.config)
        self.content_hash_index = ContentHashIndex(self.config)
        self._download_metadata_by_url = {}
        self._unsupported_manifest_entries = []
        self.max_html_bytes = int(self.config.get("crawler.security.max_html_bytes"))
        self.max_video_bytes = int(self.config.get("crawler.security.max_video_bytes"))

        # 允许的视频扩展名，从配置动态读取，消除硬编码
        self.allowed_extensions = set(
            self.config.get(
                "crawler.allowed_video_extensions",
                [".mp4", ".webm", ".avi", ".mov", ".mkv", ".ogg", ".m3u8", ".mpd"],
            )
        )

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
        self._download_metadata_by_url = {}
        self._unsupported_manifest_entries = []
        self._last_browser_diagnostics = browser_probe_not_used(
            self._browser_fallback_enabled()
        )
        saved_paths = []
        max_videos_to_download = int(self.config.get("crawler.max_videos_to_download", 5))
        seen_media_urls = set()
        navigator = PaginationNavigator(
            self.config,
            self._fetch_html,
            self.robots_checker,
            self._delay_with_jitter,
        )

        for page_url, html_content in navigator.iter_pages(url):
            for video_url in self._extract_video_urls(page_url, html_content):
                if video_url in seen_media_urls:
                    continue
                if len(seen_media_urls) >= max_videos_to_download:
                    break
                if seen_media_urls:
                    self._delay_with_jitter()
                seen_media_urls.add(video_url)

                local_path = self._download_video(video_url, save_dir)
                if not local_path:
                    self._record_unsupported_manifest(page_url, video_url, "static")
                    continue
                if local_path:
                    if local_path not in saved_paths:
                        saved_paths.append(local_path)
                    asset = build_crawl_asset(
                        media_type="video",
                        source_page_url=page_url,
                        source_url=video_url,
                        local_path=local_path,
                        discovery_stage="static",
                    )
                    asset.update(self._download_metadata_by_url.get(video_url, {}))
                    self._last_crawl_assets.append(asset)
            if len(seen_media_urls) >= max_videos_to_download:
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
        dom_candidates = self._extract_video_urls(url, rendered.get("html", ""))
        sniffed_candidates = (rendered.get("media_urls") or {}).get("video", [])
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
        candidates = candidate_set.combined_candidates()

        saved_paths = []
        self._last_crawl_assets = []
        self._download_metadata_by_url = {}
        self._unsupported_manifest_entries = []
        for index, video_url in enumerate(unique_preserving_order(candidates)):
            if index > 0:
                self._delay_with_jitter()
            local_path = self._download_video(video_url, save_dir)
            if not local_path:
                self._record_unsupported_manifest(url, video_url, "browser")
                continue
            if local_path:
                if local_path not in saved_paths:
                    saved_paths.append(local_path)
                asset = build_crawl_asset(
                    media_type="video",
                    source_page_url=url,
                    source_url=video_url,
                    local_path=local_path,
                    discovery_stage="browser",
                )
                asset.update(self._download_metadata_by_url.get(video_url, {}))
                self._last_crawl_assets.append(asset)
        return saved_paths

    def crawl_with_diagnostics(self, url: str, save_dir: str = None) -> dict:
        robots_result = self.robots_checker.evaluate(url)
        if not robots_result.get("allowed"):
            return {
                "saved_paths": [],
                "assets": [],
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
                self._last_browser_diagnostics = browser_probe_unavailable(browser_error)
        if saved_paths:
            status = "success"
            message = f"Downloaded {len(saved_paths)} video asset(s)."
            stage = "browser" if browser_fallback_used else "download"
        else:
            status = "empty"
            message = browser_error or "No downloadable video assets were found in the static page response."
            stage = "browser" if browser_error else "extract"

        assets = list(getattr(self, "_last_crawl_assets", []))
        browser_probe = getattr(
            self,
            "_last_browser_diagnostics",
            browser_probe_not_used(self._browser_fallback_enabled()),
        )
        unsupported_manifests = list(getattr(self, "_unsupported_manifest_entries", []))
        if not saved_paths and unsupported_manifests and not browser_error:
            message = (
                "DASH MPD manifest(s) were detected, but DASH segment downloading "
                "is not supported yet. Use HLS or direct video URLs for automated download."
            )
            stage = "download"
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
                "unsupported_manifest_count": len(unsupported_manifests),
                "unsupported_manifests": unsupported_manifests,
                "duplicate_content_count": sum(
                    1 for asset in assets if asset.get("duplicate_content")
                ),
                **pagination_diagnostics,
                **summarize_crawl_assets(assets),
            },
        }

    def _register_downloaded_video(self, video_url: str, local_path: str) -> str:
        result = self.content_hash_index.register_download(local_path, media_type="video")
        self._download_metadata_by_url[video_url] = {
            "content_hash": result.get("content_hash"),
            "duplicate_content": bool(result.get("duplicate_content")),
            "duplicate_of": result.get("duplicate_of"),
            "size_bytes": result.get("size_bytes"),
        }
        return result["local_path"]

    def _unsupported_manifest_type(self, video_url: str) -> str:
        parsed_url = urlparse(video_url)
        _, ext = os.path.splitext(parsed_url.path)
        if ext.lower() == ".mpd":
            return "dash"
        return ""

    def _record_unsupported_manifest(
        self,
        source_page_url: str,
        source_url: str,
        discovery_stage: str,
    ) -> None:
        metadata = self._download_metadata_by_url.get(source_url, {})
        if not metadata.get("unsupported_manifest"):
            return
        entry = {
            "source_page_url": source_page_url,
            "source_url": source_url,
            "discovery_stage": discovery_stage,
            "manifest_type": metadata.get("manifest_type"),
            "message": metadata.get("message"),
        }
        if entry not in self._unsupported_manifest_entries:
            self._unsupported_manifest_entries.append(entry)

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
        nodes = self._get_dom_filtered_soup_nodes(base_url, html, "video")
        video_urls = set()

        def process_video_node(video):
            src = video.get('src')
            if src:
                full_url = urljoin(base_url, src)
                parsed = urlparse(full_url)
                if parsed.scheme in ('http', 'https'):
                    video_urls.add(full_url)
            for url in collect_attr_urls(base_url, video, ("data-src", "data-original-src")):
                video_urls.add(url)

        def process_source_node(source):
            src = source.get('src')
            if src:
                full_url = urljoin(base_url, src)
                parsed = urlparse(full_url)
                if parsed.scheme in ('http', 'https'):
                    _, ext = os.path.splitext(parsed.path)
                    type_attr = source.get('type', '')
                    type_attr_lower = type_attr.lower()
                    if (
                        ext.lower() in self.allowed_extensions
                        or 'video' in type_attr_lower
                        or 'dash' in type_attr_lower
                    ):
                        video_urls.add(full_url)
            for url in collect_attr_urls(base_url, source, ("data-src", "data-original-src")):
                parsed = urlparse(url)
                _, ext = os.path.splitext(parsed.path)
                type_attr = source.get('type', '')
                if (
                    ext.lower() in self.allowed_extensions
                    or 'video' in type_attr.lower()
                    or 'mpegurl' in type_attr.lower()
                    or 'dash' in type_attr.lower()
                ):
                    video_urls.add(url)

        def process_a_node(a):
            href = a.get('href')
            if href:
                full_url = urljoin(base_url, href)
                parsed = urlparse(full_url)
                if parsed.scheme in ('http', 'https'):
                    _, ext = os.path.splitext(parsed.path)
                    if ext.lower() in self.allowed_extensions:
                        video_urls.add(full_url)

        for node in nodes:
            # 1. 节点自身是 video 标签
            if node.name == 'video':
                process_video_node(node)
            # 2. 节点自身是 source 标签
            elif node.name == 'source':
                process_source_node(node)
            # 3. 节点自身是 a 标签
            elif node.name == 'a':
                process_a_node(node)
            # 4. 否则，在后代中查找
            else:
                for video in node.find_all('video'):
                    process_video_node(video)
                for source in node.find_all('source'):
                    process_source_node(source)
                for a in node.find_all('a'):
                    process_a_node(a)
                for meta in node.find_all('meta'):
                    key = (meta.get("property") or meta.get("name") or "").lower()
                    if key in {
                        "og:video",
                        "og:video:url",
                        "og:video:secure_url",
                        "twitter:player:stream",
                    }:
                        url = to_http_url(base_url, meta.get("content"))
                        if url:
                            video_urls.add(url)

        soup = BeautifulSoup(html, 'html.parser')
        for url in filter_urls_by_extensions(
            collect_structured_media_urls(base_url, soup, "video"),
            self.allowed_extensions,
        ):
            video_urls.add(url)
        for script in soup.find_all("script"):
            for url in collect_embedded_media_urls(
                base_url,
                script.string or script.get_text("", strip=True),
                self.allowed_extensions,
            ):
                video_urls.add(url)

        return unique_preserving_order(video_urls)

    def _download_video(self, video_url: str, save_dir: str) -> str:
        import random
        # 获取文件扩展名，默认为 .mp4
        parsed_url = urlparse(video_url)
        _, ext = os.path.splitext(parsed_url.path)
        ext = ext.lower()

        manifest_type = self._unsupported_manifest_type(video_url)
        if manifest_type:
            if bool(self.config.get("crawler.dash.enabled", True)):
                print(f"[Crawler] Detected DASH MPD manifest. Using DASH downloader: {video_url}")
                downloader = DASHDownloader(self.config)
                downloaded_path = downloader.download(video_url, save_dir)
                if downloaded_path:
                    registered_path = self._register_downloaded_video(
                        video_url,
                        downloaded_path,
                    )
                    self._download_metadata_by_url[video_url].update(
                        {
                            "manifest_type": manifest_type,
                            "download_method": "dash",
                        }
                    )
                    return registered_path
                failure_message = (
                    downloader.last_error
                    or "DASH MPD manifest detected, but no downloadable segments were produced."
                )
            else:
                failure_message = (
                    "DASH MPD manifest detected, but DASH downloading is disabled "
                    "by crawler.dash.enabled."
                )
            self._download_metadata_by_url[video_url] = {
                "unsupported_manifest": True,
                "manifest_type": manifest_type,
                "download_supported": False,
                "message": failure_message,
            }
            return ""

        is_m3u8 = (ext == ".m3u8")
        target_ext = ".mp4" if is_m3u8 else ext

        if target_ext not in self.allowed_extensions and not is_m3u8:
            target_ext = ".mp4"  # 缺省扩展名

        # 生成唯一的文件名
        url_hash = hashlib.md5(video_url.encode('utf-8')).hexdigest()
        filename = f"vid_{url_hash}{target_ext}"
        local_path = os.path.join(save_dir, filename)

        if os.path.exists(local_path):
            return self._register_downloaded_video(video_url, local_path)

        # 引入 DBManager，根据视频的哈希文件名，检索是否在视频表中登记过以防无谓下载
        from src.db.db_manager import DBManager
        db_mgr = DBManager(self.config)
        try:
            tasks = db_mgr.get_all_video_tasks()
            for task in tasks:
                # 模糊检索文件名是否在路径中已经存在
                if filename in (task.get("video_path") or "") or filename in (task.get("processed_video_path") or ""):
                    print(f"[Crawler Deduplicate] 数据库检测到视频文件名已在任务中登记，熔断跳过视频下载: {video_url}")
                    existing_path = task.get("video_path") or task.get("processed_video_path")
                    if existing_path and os.path.isfile(existing_path):
                        return self._register_downloaded_video(video_url, existing_path)
                    return existing_path
        except Exception as e:
            print(f"Warning: Failed to verify video presence in database: {e}")

        # 如果是 M3U8 流，调用专用的 M3U8Downloader 进行并发分片下载与自动合并
        if is_m3u8:
            print(f"[Crawler] 检测到流媒体 M3U8 格式。即将使用多线程分片下载器: {video_url}")
            downloader = M3U8Downloader(self.config)
            downloaded_path = downloader.download(video_url, save_dir)
            if not downloaded_path:
                return ""
            return self._register_downloaded_video(video_url, downloaded_path)

        # 下载普通整视频文件，引入临时 .tmp 文件与 HTTP Range 断点续传机制
        tmp_path = local_path + ".tmp"
        for attempt in range(self.max_retries):
            try:
                headers = self._get_random_headers()
                self._inject_cookies_into_headers(video_url, headers)
                apply_request_credentials(self.config, video_url, headers)
                proxies = self._get_random_proxy()

                # 检查本地是否存在未完成的分片临时文件
                existing_size = 0
                if os.path.exists(tmp_path):
                    existing_size = os.path.getsize(tmp_path)

                if existing_size > 0:
                    headers["Range"] = f"bytes={existing_size}-"
                    print(f"[Video Crawler] 发现残缺临时视频文件（{existing_size / 1048576:.2f} MB），尝试 HTTP Range 断点续传...")

                # 开启 stream=True 避免大视频将内存撑爆
                response = self.http_client.get(
                    video_url,
                    headers=headers,
                    proxies=proxies,
                    timeout=self.timeout,
                    stream=True,
                )

                chunk_size = int(self.config.get("crawler.video_download_chunk_size", 1048576))
                remaining_bytes = self.max_video_bytes - existing_size
                if remaining_bytes <= 0:
                    response.close()
                    raise ValueError("Existing partial video exceeds the configured size limit.")
                response_chunks = iter_content_limited(
                    response,
                    chunk_size=chunk_size,
                    max_bytes=remaining_bytes,
                )

                if response.status_code == 206 and existing_size > 0:
                    print(f"[Video Crawler] 服务器支持 Range 断点续传，继续追加下载...")
                    with open(tmp_path, 'ab') as f:
                        for chunk in response_chunks:
                            if chunk:
                                f.write(chunk)
                elif response.status_code == 200:
                    if existing_size > 0:
                        print(f"[Video Crawler] 服务器不支持 Range 断点续传，重置从零下载...")
                    with open(tmp_path, 'wb') as f:
                        for chunk in response_chunks:
                            if chunk:
                                f.write(chunk)
                else:
                    if response.status_code == 416:  # 范围越界，可能文件事实上已经传完
                        if os.path.exists(tmp_path):
                            import shutil
                            try:
                                shutil.move(tmp_path, local_path)
                                return self._register_downloaded_video(video_url, local_path)
                            except Exception:
                                pass
                    print(f"[Video Crawler] HTTP 错误代码 {response.status_code}，重试中...")
                    continue

                # 下载成功结束，安全将临时文件重命名为成品视频文件
                if os.path.exists(tmp_path) and os.path.getsize(tmp_path) > 0:
                    import shutil
                    shutil.move(tmp_path, local_path)
                    response.close()
                    return self._register_downloaded_video(video_url, local_path)
            except (requests.RequestException, ValueError) as e:
                print(f"Attempt {attempt + 1} failed download for {video_url}: {e}")
                if attempt < self.max_retries - 1:
                    sleep_time = self.retry_initial_delay * (self.retry_backoff_factor ** attempt)
                    sleep_time = sleep_time * (0.9 + 0.2 * random.random())
                    time.sleep(sleep_time)

        # 下载失败，绝对不删 .tmp 临时分片缓存，以备下一次继续断点续传
        return ""
