from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from bs4 import BeautifulSoup

from src.config.config_manager import ConfigManager
from src.crawler.browser_renderer import BrowserRendererUnavailable, PlaywrightBrowserRenderer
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
from src.crawler.request_credentials import apply_request_credentials
from src.crawler.robots_policy import RobotsComplianceChecker
from src.security.http_client import SafeHttpClient, read_text_limited


MEDIA_URL_PATTERN = re.compile(r"https?://[^\s\"'<>]+", re.IGNORECASE)
SENSITIVE_QUERY_KEY_PATTERN = re.compile(
    r"(token|key|secret|signature|sig|auth|session|cookie|credential|expires|policy)",
    re.IGNORECASE,
)
LOGIN_TEXT_PATTERN = re.compile(
    r"(login|sign in|log in|signin|account|member|会员|登录|登陆|请先登录|账号)",
    re.IGNORECASE,
)
LOAD_MORE_TEXT_PATTERN = re.compile(
    r"(load more|show more|more results|next page|加载更多|查看更多|下一页|更多)",
    re.IGNORECASE,
)
APP_ROOT_PATTERN = re.compile(r"(app|root|__next|nuxt|svelte|vite)", re.IGNORECASE)
CSS_IDENTIFIER_PATTERN = re.compile(r"^-?[A-Za-z_][A-Za-z0-9_-]*$")
DOM_SELECTOR_POSITIVE_TERMS = {
    "article",
    "asset",
    "content",
    "gallery",
    "grid",
    "image",
    "list",
    "main",
    "media",
    "photo",
    "picture",
    "player",
    "product",
    "shot",
    "stream",
    "video",
}
DOM_SELECTOR_NEGATIVE_TERMS = {
    "ad",
    "ads",
    "avatar",
    "banner",
    "cookie",
    "footer",
    "header",
    "icon",
    "logo",
    "nav",
    "promo",
    "sidebar",
    "sponsor",
    "tracking",
}


@dataclass
class PreflightFetchResult:
    final_url: str
    status_code: int
    content_type: str
    html: str


class SiteCapabilityAnalyzer:
    def __init__(self, config: ConfigManager):
        self.config = config
        self.http_client = SafeHttpClient(config)
        self.robots_checker = RobotsComplianceChecker(config, self.http_client)
        self.browser_renderer = PlaywrightBrowserRenderer(config)
        self.max_html_bytes = int(config.get("crawler.security.max_html_bytes", 4194304))
        self.max_candidate_preview = int(
            config.get("crawler.preflight.max_candidate_preview", 12)
        )
        self.max_dom_selector_recommendations = int(
            config.get("crawler.preflight.max_dom_selector_recommendations", 4)
        )
        self.dom_selector_min_media_count = int(
            config.get("crawler.preflight.dom_selector_min_media_count", 1)
        )
        self.dom_selector_min_score = int(
            config.get("crawler.preflight.dom_selector_min_score", 11)
        )
        self.default_exclude_keywords = [
            str(keyword).strip().lower()
            for keyword in config.get(
                "crawler.media_filters.default_exclude_path_keywords",
                [],
            )
            if str(keyword).strip()
        ]

    def analyze(self, url: str, media_type: str = "image") -> dict[str, Any]:
        normalized_media_type = media_type if media_type in {"image", "video"} else "image"
        parsed = urlparse(url)
        hostname = parsed.hostname or ""

        robots_result = self.robots_checker.evaluate(url)
        if not robots_result.get("allowed"):
            return {
                "status": "blocked",
                "stage": robots_result.get("stage", "robots"),
                "url": url,
                "host": hostname,
                "media_type": normalized_media_type,
                "robots": self._public_robots(robots_result),
                "page": {},
                "signals": {},
                "recommended_options": self._default_recommended_options(),
                "recommendations": [
                    {
                        "level": "blocker",
                        "title": "robots.txt 不允许采集",
                        "message": robots_result.get("message")
                        or "目标页面被 robots.txt 策略阻止。",
                        "action": "确认站点授权或更换允许采集的来源。",
                    }
                ],
            }

        fetch_result = self._fetch_static_page(url)
        soup = BeautifulSoup(fetch_result.html, "html.parser")
        static_image_urls = self._extract_images(fetch_result.final_url, fetch_result.html)
        static_video_urls = self._extract_videos(fetch_result.final_url, fetch_result.html)
        page_signals = self._inspect_page(fetch_result.final_url, fetch_result.html, soup)
        browser_signals = self._inspect_browser(fetch_result.final_url, normalized_media_type)
        browser_image_urls = browser_signals.pop("browser_image_preview_raw", [])
        browser_video_urls = browser_signals.pop("browser_video_preview_raw", [])

        signals = {
            **page_signals,
            **browser_signals,
            "static_image_candidates": len(static_image_urls),
            "static_video_candidates": len(static_video_urls),
            "image_candidate_preview": self._redacted_url_list(
                [*static_image_urls, *browser_image_urls]
            ),
            "video_candidate_preview": self._redacted_url_list(
                [*static_video_urls, *browser_video_urls]
            ),
        }
        candidates = {
            "image": [
                *self._candidate_items(static_image_urls, "image", "static"),
                *self._candidate_items(browser_image_urls, "image", "browser"),
            ][: self.max_candidate_preview],
            "video": [
                *self._candidate_items(static_video_urls, "video", "static"),
                *self._candidate_items(browser_video_urls, "video", "browser"),
            ][: self.max_candidate_preview],
        }
        recommended_options = self._build_recommended_options(
            media_type=normalized_media_type,
            signals=signals,
            candidates=candidates,
            soup=soup,
        )
        recommendations = self._build_recommendations(
            media_type=normalized_media_type,
            signals=signals,
            robots_result=robots_result,
            recommended_options=recommended_options,
        )

        status = "ready"
        if any(item["level"] == "warning" for item in recommendations):
            status = "needs_review"
        if any(item["level"] == "blocker" for item in recommendations):
            status = "blocked"

        return {
            "status": status,
            "stage": "preflight",
            "url": url,
            "host": hostname,
            "media_type": normalized_media_type,
            "robots": self._public_robots(robots_result),
            "page": {
                "final_url": fetch_result.final_url,
                "http_status": fetch_result.status_code,
                "content_type": fetch_result.content_type,
                "html_bytes": len(fetch_result.html.encode("utf-8")),
                "title": self._page_title(soup),
            },
            "signals": signals,
            "candidates": candidates,
            "recommended_options": recommended_options,
            "recommendations": recommendations,
        }

    def discover_links(
        self,
        url: str,
        *,
        max_links: int = 20,
        same_host_only: bool = True,
        include_seed: bool = True,
    ) -> dict[str, Any]:
        parsed_seed = urlparse(url)
        seed_host = (parsed_seed.hostname or "").lower()
        safe_limit = max(1, int(max_links or 20))

        robots_result = self.robots_checker.evaluate(url)
        if not robots_result.get("allowed"):
            return {
                "status": "blocked",
                "stage": robots_result.get("stage", "robots"),
                "url": url,
                "host": seed_host,
                "links": [],
                "skipped_count": 0,
                "robots": self._public_robots(robots_result),
                "message": robots_result.get("message")
                or "目标页面被 robots.txt 策略阻止。",
            }

        fetch_result = self._fetch_static_page(url)
        links: list[str] = []
        skipped_count = 0

        def add_link(candidate_url: str | None, base_url: str | None = None) -> None:
            nonlocal skipped_count
            if len(links) >= safe_limit:
                return
            resolved_url = to_http_url(base_url or fetch_result.final_url, candidate_url)
            if not resolved_url:
                skipped_count += 1
                return
            resolved_host = (urlparse(resolved_url).hostname or "").lower()
            if same_host_only and resolved_host != seed_host:
                skipped_count += 1
                return
            if resolved_url in links:
                return
            links.append(resolved_url)

        def resolve_sitemap_url(
            candidate_url: str | None,
            base_url: str | None = None,
        ) -> str | None:
            nonlocal skipped_count
            resolved_url = to_http_url(base_url or fetch_result.final_url, candidate_url)
            if not resolved_url:
                skipped_count += 1
                return None
            resolved_host = (urlparse(resolved_url).hostname or "").lower()
            if same_host_only and resolved_host != seed_host:
                skipped_count += 1
                return None
            return resolved_url

        def add_sitemap_links(sitemap_result: PreflightFetchResult) -> None:
            sitemap_pages, nested_sitemaps = self._extract_sitemap_links(
                sitemap_result.html
            )
            for page_url in sitemap_pages:
                if len(links) >= safe_limit:
                    break
                add_link(page_url, sitemap_result.final_url)
            for sitemap_url in nested_sitemaps:
                if len(links) >= safe_limit:
                    break
                resolved_sitemap_url = resolve_sitemap_url(
                    sitemap_url,
                    sitemap_result.final_url,
                )
                if not resolved_sitemap_url:
                    continue
                try:
                    nested_result = self._fetch_static_page(resolved_sitemap_url)
                except Exception:
                    skipped_count += 1
                    continue
                nested_pages, _nested_sitemaps = self._extract_sitemap_links(
                    nested_result.html
                )
                for page_url in nested_pages:
                    if len(links) >= safe_limit:
                        break
                    add_link(page_url, nested_result.final_url)

        sitemap_pages, nested_sitemaps = self._extract_sitemap_links(fetch_result.html)
        if sitemap_pages or nested_sitemaps:
            add_sitemap_links(fetch_result)
            return {
                "status": "ready" if links else "empty",
                "stage": "sitemap_discovery",
                "url": url,
                "host": seed_host,
                "page": {
                    "final_url": fetch_result.final_url,
                    "http_status": fetch_result.status_code,
                    "content_type": fetch_result.content_type,
                    "title": None,
                },
                "links": links,
                "skipped_count": skipped_count,
                "robots": self._public_robots(robots_result),
            }

        for sitemap_url in robots_result.get("sitemap_urls") or []:
            if len(links) >= safe_limit:
                break
            resolved_sitemap_url = resolve_sitemap_url(sitemap_url)
            if not resolved_sitemap_url:
                continue
            try:
                sitemap_result = self._fetch_static_page(resolved_sitemap_url)
            except Exception:
                skipped_count += 1
                continue
            add_sitemap_links(sitemap_result)

        if links:
            return {
                "status": "ready",
                "stage": "sitemap_discovery",
                "url": url,
                "host": seed_host,
                "page": {
                    "final_url": fetch_result.final_url,
                    "http_status": fetch_result.status_code,
                    "content_type": fetch_result.content_type,
                    "title": None,
                },
                "links": links,
                "skipped_count": skipped_count,
                "robots": self._public_robots(robots_result),
            }

        soup = BeautifulSoup(fetch_result.html, "html.parser")
        if include_seed:
            add_link(fetch_result.final_url or url)

        for anchor in soup.find_all("a"):
            if len(links) >= safe_limit:
                break
            add_link(anchor.get("href"))

        return {
            "status": "ready" if links else "empty",
            "stage": "link_discovery",
            "url": url,
            "host": seed_host,
            "page": {
                "final_url": fetch_result.final_url,
                "http_status": fetch_result.status_code,
                "content_type": fetch_result.content_type,
                "title": self._page_title(soup),
            },
            "links": links,
            "skipped_count": skipped_count,
            "robots": self._public_robots(robots_result),
        }

    def _extract_sitemap_links(self, html: str) -> tuple[list[str], list[str]]:
        if not html:
            return [], []
        soup = BeautifulSoup(html, "xml")
        page_links = []
        sitemap_links = []
        for url_node in soup.find_all("url"):
            loc = url_node.find("loc")
            if loc:
                loc_text = loc.get_text("", strip=True)
                if loc_text:
                    page_links.append(loc_text)
        for sitemap_node in soup.find_all("sitemap"):
            loc = sitemap_node.find("loc")
            if loc:
                loc_text = loc.get_text("", strip=True)
                if loc_text:
                    sitemap_links.append(loc_text)
        return unique_preserving_order(page_links), unique_preserving_order(sitemap_links)

    def _fetch_static_page(self, url: str) -> PreflightFetchResult:
        headers = dict(self.config.get("crawler.headers", {}) or {})
        apply_request_credentials(self.config, url, headers)
        response = self.http_client.get(
            url,
            headers=headers,
            timeout=self.config.get("crawler.timeout_seconds", 15),
            stream=True,
        )
        try:
            html = ""
            content_type = response.headers.get("content-type", "")
            if response.status_code == 200:
                html = read_text_limited(
                    response,
                    chunk_size=int(self.config.get("crawler.download_chunk_size", 8192)),
                    max_bytes=self.max_html_bytes,
                )
            return PreflightFetchResult(
                final_url=getattr(response, "url", url) or url,
                status_code=int(getattr(response, "status_code", 0) or 0),
                content_type=content_type,
                html=html,
            )
        finally:
            close = getattr(response, "close", None)
            if close:
                close()

    def _extract_images(self, url: str, html: str) -> list[str]:
        if not html:
            return []
        allowed_extensions = self.config.get(
            "crawler.allowed_image_extensions",
            [".jpg", ".jpeg", ".png", ".webp", ".bmp"],
        )
        soup = BeautifulSoup(html, "html.parser")
        candidates = []
        for img in soup.find_all("img"):
            candidates.extend(
                collect_attr_urls(
                    url,
                    img,
                    (
                        "src",
                        "data-src",
                        "data-original",
                        "data-original-src",
                        "data-lazy-src",
                    ),
                )
            )
            candidates.extend(
                collect_srcset_urls(
                    url,
                    img,
                    ("srcset", "data-srcset", "data-lazy-srcset"),
                )
            )
            candidates.extend(
                collect_css_urls(
                    url,
                    img,
                    (
                        "style",
                        "data-bg",
                        "data-background",
                        "data-background-image",
                        "data-lazy-background",
                    ),
                )
            )
        for source in soup.find_all("source"):
            candidates.extend(collect_attr_urls(url, source, ("src", "data-src")))
            candidates.extend(collect_srcset_urls(url, source, ("srcset", "data-srcset")))
        for meta in soup.find_all("meta"):
            key = (meta.get("property") or meta.get("name") or "").lower()
            if key in {"og:image", "og:image:url", "og:image:secure_url", "twitter:image"}:
                media_url = to_http_url(url, meta.get("content"))
                if media_url:
                    candidates.append(media_url)
        for video in soup.find_all("video"):
            candidates.extend(collect_attr_urls(url, video, ("poster", "data-poster")))
        for element in soup.find_all(True):
            candidates.extend(
                collect_css_urls(
                    url,
                    element,
                    (
                        "style",
                        "data-bg",
                        "data-background",
                        "data-background-image",
                        "data-lazy-background",
                    ),
                )
            )
        candidates.extend(collect_structured_media_urls(url, soup, "image"))
        for script in soup.find_all("script"):
            candidates.extend(
                collect_embedded_media_urls(
                    url,
                    script.string or script.get_text("", strip=True),
                    allowed_extensions,
                )
            )
        return filter_urls_by_extensions(candidates, allowed_extensions)

    def _extract_videos(self, url: str, html: str) -> list[str]:
        if not html:
            return []
        allowed_extensions = self.config.get(
            "crawler.allowed_video_extensions",
            [".mp4", ".webm", ".avi", ".mov", ".mkv", ".ogg", ".m3u8", ".mpd"],
        )
        soup = BeautifulSoup(html, "html.parser")
        candidates = []
        for video in soup.find_all("video"):
            candidates.extend(
                collect_attr_urls(
                    url,
                    video,
                    ("src", "data-src", "data-original-src"),
                )
            )
        for source in soup.find_all("source"):
            type_attr = (source.get("type") or "").lower()
            for media_url in collect_attr_urls(
                url,
                source,
                ("src", "data-src", "data-original-src"),
            ):
                path = urlparse(media_url).path.lower()
                if (
                    any(path.endswith(ext.lower()) for ext in allowed_extensions)
                    or "video" in type_attr
                    or "mpegurl" in type_attr
                    or "dash" in type_attr
                ):
                    candidates.append(media_url)
        for link in soup.find_all("a"):
            media_url = to_http_url(url, link.get("href"))
            if media_url:
                candidates.append(media_url)
        for media_url in MEDIA_URL_PATTERN.findall(html):
            candidates.append(media_url.rstrip("),;]'\""))
        candidates.extend(collect_structured_media_urls(url, soup, "video"))
        for script in soup.find_all("script"):
            candidates.extend(
                collect_embedded_media_urls(
                    url,
                    script.string or script.get_text("", strip=True),
                    allowed_extensions,
                )
            )
        return filter_urls_by_extensions(
            unique_preserving_order(candidates),
            allowed_extensions,
        )

    def _inspect_page(self, url: str, html: str, soup: BeautifulSoup) -> dict[str, Any]:
        text = soup.get_text(" ", strip=True)
        scripts = soup.find_all("script")
        lazy_media = soup.select(
            "img[data-src], img[data-original], img[data-lazy-src], "
            "source[data-src], video[data-src], [loading='lazy']"
        )
        load_more_controls = [
            element.get_text(" ", strip=True)[:80]
            for element in soup.select("button, a, [role='button']")
            if LOAD_MORE_TEXT_PATTERN.search(element.get_text(" ", strip=True) or "")
        ][:5]
        pagination_links = [
            link.get("href")
            for link in soup.select("a[rel='next'], a[href*='page='], a[href*='/page/']")
            if link.get("href")
        ][:5]
        app_roots = [
            element.get("id") or "class:" + " ".join(element.get("class", []))
            for element in soup.find_all(["div", "main"], limit=80)
            if APP_ROOT_PATTERN.search(
                (element.get("id") or "") + " " + " ".join(element.get("class", []))
            )
        ][:5]
        html_lower = html.lower()
        media_urls = MEDIA_URL_PATTERN.findall(html)
        m3u8_mentions = [
            media_url.rstrip("),;]'\"")
            for media_url in media_urls
            if ".m3u8" in media_url.lower()
        ][:5]
        dash_manifest_mentions = [
            media_url.rstrip("),;]'\"")
            for media_url in media_urls
            if ".mpd" in media_url.lower()
        ][:5]
        direct_media_mentions = [
            media_url.rstrip("),;]'\"")
            for media_url in media_urls
            if any(
                marker in media_url.lower()
                for marker in (
                    ".mp4",
                    ".webm",
                    ".mov",
                    ".mkv",
                    ".m3u8",
                    ".mpd",
                    ".jpg",
                    ".jpeg",
                    ".png",
                    ".webp",
                )
            )
        ][:8]
        return {
            "script_count": len(scripts),
            "lazy_media_count": len(lazy_media),
            "load_more_control_count": len(load_more_controls),
            "load_more_preview": load_more_controls,
            "pagination_link_count": len(pagination_links),
            "pagination_preview": pagination_links,
            "app_root_count": len(app_roots),
            "app_root_preview": app_roots,
            "m3u8_mention_count": len(m3u8_mentions),
            "m3u8_preview": m3u8_mentions,
            "dash_manifest_mention_count": len(dash_manifest_mentions),
            "dash_manifest_preview": dash_manifest_mentions,
            "direct_media_mention_count": len(direct_media_mentions),
            "direct_media_preview": direct_media_mentions,
            "login_signal": bool(LOGIN_TEXT_PATTERN.search(text)),
            "inline_json_signal": "__NEXT_DATA__" in html
            or "application/ld+json" in html_lower
            or "window.__" in html_lower,
        }

    def _inspect_browser(self, url: str, media_type: str) -> dict[str, Any]:
        if not self.browser_renderer.is_enabled():
            return {
                "browser_probe_enabled": False,
                "browser_probe_status": "skipped",
                "browser_image_candidates": 0,
                "browser_video_candidates": 0,
                "browser_resource_count": 0,
            }

        try:
            rendered = self.browser_renderer.render(url)
        except BrowserRendererUnavailable as exc:
            return {
                "browser_probe_enabled": True,
                "browser_probe_status": "unavailable",
                "browser_probe_error": str(exc),
                "browser_image_candidates": 0,
                "browser_video_candidates": 0,
                "browser_resource_count": 0,
            }
        except Exception as exc:
            return {
                "browser_probe_enabled": True,
                "browser_probe_status": "error",
                "browser_probe_error": str(exc),
                "browser_image_candidates": 0,
                "browser_video_candidates": 0,
                "browser_resource_count": 0,
            }

        html = rendered.get("html", "") or ""
        resource_urls = rendered.get("resource_urls", []) or []
        browser_images = self._extract_images(url, html)
        browser_videos = self._extract_videos(url, html)
        image_extensions = set(self.config.get("crawler.allowed_image_extensions", []))
        video_extensions = set(self.config.get("crawler.allowed_video_extensions", []))
        browser_images.extend(self._filter_resource_urls(resource_urls, image_extensions))
        browser_videos.extend(self._filter_resource_urls(resource_urls, video_extensions))
        return {
            "browser_probe_enabled": True,
            "browser_probe_status": "completed",
            "browser_image_candidates": len(dict.fromkeys(browser_images)),
            "browser_video_candidates": len(dict.fromkeys(browser_videos)),
            "browser_image_preview_raw": unique_preserving_order(browser_images)[
                : self.max_candidate_preview
            ],
            "browser_video_preview_raw": unique_preserving_order(browser_videos)[
                : self.max_candidate_preview
            ],
            "browser_resource_count": len(resource_urls),
        }

    def _filter_resource_urls(self, urls: list[str], extensions: set[str]) -> list[str]:
        if not extensions:
            return []
        matched = []
        for url in urls:
            path = urlparse(url).path.lower()
            if any(path.endswith(ext.lower()) for ext in extensions):
                matched.append(url)
        return matched

    def _build_recommended_options(
        self,
        media_type: str,
        signals: dict[str, Any],
        candidates: dict[str, list[dict[str, str]]] | None = None,
        soup: BeautifulSoup | None = None,
    ) -> dict[str, Any]:
        static_count = signals.get(f"static_{media_type}_candidates", 0)
        dynamic_score = sum(
            1
            for value in (
                signals.get("lazy_media_count", 0) > 0,
                signals.get("load_more_control_count", 0) > 0,
                signals.get("app_root_count", 0) > 0,
                signals.get("inline_json_signal", False),
                static_count == 0 and signals.get("script_count", 0) >= 8,
            )
            if value
        )
        pagination_enabled = signals.get("pagination_link_count", 0) > 0
        browser_enabled = dynamic_score >= 2 or (
            media_type == "video"
            and (
                signals.get("m3u8_mention_count", 0) > 0
                or signals.get("dash_manifest_mention_count", 0) > 0
            )
        )

        site_profile = ""
        if pagination_enabled:
            site_profile = "paged_gallery"
        if browser_enabled:
            site_profile = "dynamic_gallery"
        candidate_items = (candidates or {}).get(media_type, [])

        return {
            "site_profile": site_profile,
            "browser_fallback": {
                "enabled": browser_enabled,
                "scroll_steps": 6 if signals.get("load_more_control_count", 0) > 0 else 3,
                "auto_interact": signals.get("load_more_control_count", 0) > 0,
                "response_sniff_enabled": browser_enabled or media_type == "video",
            },
            "pagination": {
                "enabled": pagination_enabled,
                "max_pages": 5 if pagination_enabled else 3,
            },
            "dom_selectors": self._recommend_dom_selectors(soup, media_type),
            "media_filters": self._recommend_media_filters(candidate_items),
        }

    def _build_recommendations(
        self,
        *,
        media_type: str,
        signals: dict[str, Any],
        robots_result: dict[str, Any],
        recommended_options: dict[str, Any],
    ) -> list[dict[str, str]]:
        recommendations = []
        if robots_result.get("robots_allowed") is True:
            recommendations.append(
                {
                    "level": "info",
                    "title": "robots.txt 允许访问",
                    "message": robots_result.get("message")
                    or "目标页面通过 robots.txt 检查。",
                    "action": "继续确认授权来源后再采集。",
                }
            )

        static_count = signals.get(f"static_{media_type}_candidates", 0)
        browser_count = signals.get(f"browser_{media_type}_candidates", 0)
        if static_count > 0:
            recommendations.append(
                {
                    "level": "info",
                    "title": "静态页面已有媒体候选",
                    "message": f"静态 HTML 中发现 {static_count} 个候选资源。",
                    "action": "可先使用通用策略小批量采集。",
                }
            )
        elif browser_count > 0:
            recommendations.append(
                {
                    "level": "info",
                    "title": "浏览器探测发现媒体候选",
                    "message": f"真实浏览器渲染后发现 {browser_count} 个候选资源。",
                    "action": "保留动态网页渲染，并开启响应链接嗅探。",
                }
            )
        else:
            recommendations.append(
                {
                    "level": "warning",
                    "title": "未发现可直接下载的媒体",
                    "message": "页面可能依赖登录、接口分页、播放器脚本或更深层跳转。",
                    "action": "尝试登录会话、站点选择器或动态网页渲染后再次预检。",
                }
            )

        if recommended_options["browser_fallback"]["enabled"]:
            recommendations.append(
                {
                    "level": "warning",
                    "title": "建议启用动态网页渲染",
                    "message": "页面存在懒加载、前端应用或加载更多控件迹象。",
                    "action": "应用建议参数后再执行采集。",
                }
            )

        if recommended_options["pagination"]["enabled"]:
            recommendations.append(
                {
                    "level": "info",
                    "title": "检测到分页入口",
                    "message": "页面包含 next/page 类链接。",
                    "action": "开启分页采集，并先限制页数做小批量验证。",
                }
            )

        if signals.get("login_signal"):
            recommendations.append(
                {
                    "level": "warning",
                    "title": "页面可能需要登录",
                    "message": "页面文本中出现登录或会员相关提示。",
                    "action": "如你拥有合法账号和采集授权，请使用数据库登录会话。",
                }
            )

        if media_type == "video" and signals.get("m3u8_mention_count", 0) > 0:
            recommendations.append(
                {
                    "level": "info",
                    "title": "检测到 HLS 播放流",
                    "message": "页面中出现 .m3u8 线索。",
                    "action": "保持视频采集模式，确认 ffmpeg/HLS 下载能力可用。",
                }
            )

        if media_type == "video" and signals.get("dash_manifest_mention_count", 0) > 0:
            recommendations.append(
                {
                    "level": "warning",
                    "title": "检测到 DASH 播放流",
                    "message": "页面中出现 .mpd manifest 线索。",
                    "action": "当前会记录 DASH 入口但暂不自动下载 DASH 分片；优先确认是否存在 HLS 或直链视频。",
                }
            )

        return recommendations

    def _default_recommended_options(self) -> dict[str, Any]:
        return {
            "site_profile": "",
            "browser_fallback": {
                "enabled": False,
                "scroll_steps": 3,
                "auto_interact": True,
                "response_sniff_enabled": True,
            },
            "pagination": {
                "enabled": False,
                "max_pages": 3,
            },
            "dom_selectors": [],
            "media_filters": {
                "include_hosts": [],
                "exclude_hosts": [],
                "include_path_keywords": [],
                "exclude_path_keywords": [],
                "extensions": [],
            },
        }

    def _recommend_dom_selectors(
        self,
        soup: BeautifulSoup | None,
        media_type: str,
    ) -> list[str]:
        if soup is None:
            return []
        media_nodes = self._media_nodes_for_selector_recommendation(soup, media_type)
        if not media_nodes:
            return []

        min_media_count = max(1, self.dom_selector_min_media_count)
        selector_candidates: dict[str, dict[str, Any]] = {}
        for media_node in media_nodes:
            for ancestor in self._selector_candidate_ancestors(media_node, media_type):
                selector = self._css_selector_for_element(ancestor)
                if not selector:
                    continue
                media_count = self._media_descendant_count(ancestor, media_type)
                if media_count < min_media_count:
                    continue
                score = self._score_selector_candidate(ancestor, media_count)
                if score < self.dom_selector_min_score:
                    continue
                current = selector_candidates.get(selector)
                if current is None or score > current["score"]:
                    selector_candidates[selector] = {
                        "selector": selector,
                        "score": score,
                        "media_count": media_count,
                    }

        ranked = sorted(
            selector_candidates.values(),
            key=lambda item: (
                item["score"],
                item["media_count"],
                -len(item["selector"]),
            ),
            reverse=True,
        )
        return [
            item["selector"]
            for item in ranked[: max(1, self.max_dom_selector_recommendations)]
        ]

    def _media_nodes_for_selector_recommendation(
        self,
        soup: BeautifulSoup,
        media_type: str,
    ) -> list[Any]:
        if media_type == "video":
            return list(
                soup.select(
                    "video[src], video source[src], video source[data-src], "
                    "a[href$='.mp4'], a[href$='.webm'], a[href$='.m3u8'], a[href$='.mpd']"
                )
            )
        return list(
            soup.select(
                "img[src], img[data-src], img[data-original], img[data-lazy-src], "
                "picture source[srcset], picture source[data-srcset]"
            )
        )

    def _selector_candidate_ancestors(
        self,
        media_node: Any,
        media_type: str,
    ) -> list[Any]:
        skipped_tags = {"html", "body", "[document]"}
        if media_type == "video":
            skipped_tags.update({"source", "video"})
        else:
            skipped_tags.update({"img", "source", "picture"})

        ancestors = []
        for ancestor in getattr(media_node, "parents", []):
            tag = (getattr(ancestor, "name", "") or "").lower()
            if tag in skipped_tags:
                continue
            if not tag:
                continue
            ancestors.append(ancestor)
        return ancestors

    def _media_descendant_count(self, element: Any, media_type: str) -> int:
        if media_type == "video":
            return len(
                element.select(
                    "video[src], video source[src], video source[data-src], "
                    "a[href$='.mp4'], a[href$='.webm'], a[href$='.m3u8'], a[href$='.mpd']"
                )
            )
        return len(
            element.select(
                "img[src], img[data-src], img[data-original], img[data-lazy-src], "
                "picture source[srcset], picture source[data-srcset]"
            )
        )

    def _score_selector_candidate(self, element: Any, media_count: int) -> int:
        tag = (getattr(element, "name", "") or "").lower()
        identity = self._element_identity_text(element)
        score = media_count * 10
        if self._element_id(element) or self._element_class_tokens(element):
            score += 4
        if tag in {"main", "article", "section"}:
            score += 3
        elif tag in {"div", "ul", "ol"}:
            score += 1
        for term in DOM_SELECTOR_POSITIVE_TERMS:
            if term in identity:
                score += 5
        for term in DOM_SELECTOR_NEGATIVE_TERMS | set(self.default_exclude_keywords):
            if term and term in identity:
                score -= 14
        return score

    def _css_selector_for_element(self, element: Any) -> str | None:
        tag = (getattr(element, "name", "") or "").lower()
        if not tag or tag in {"html", "body", "[document]"}:
            return None
        element_id = self._element_id(element)
        if element_id:
            return f"{tag}#{element_id}"
        class_tokens = self._element_class_tokens(element)
        if class_tokens:
            return f"{tag}.{class_tokens[0]}"
        if tag in {"main", "article", "section", "figure"}:
            return tag
        return None

    def _element_id(self, element: Any) -> str:
        element_id = str(element.get("id") or "").strip()
        if CSS_IDENTIFIER_PATTERN.match(element_id):
            return element_id
        return ""

    def _element_class_tokens(self, element: Any) -> list[str]:
        classes = element.get("class") or []
        if isinstance(classes, str):
            classes = classes.split()
        tokens = [
            str(class_name).strip()
            for class_name in classes
            if CSS_IDENTIFIER_PATTERN.match(str(class_name).strip())
        ]
        return tokens

    def _element_identity_text(self, element: Any) -> str:
        pieces = [
            (getattr(element, "name", "") or "").lower(),
            self._element_id(element).lower(),
            *[class_name.lower() for class_name in self._element_class_tokens(element)],
        ]
        return " ".join(piece for piece in pieces if piece)

    def _recommend_media_filters(self, candidate_items: list[dict[str, str]]) -> dict[str, list[str]]:
        if not candidate_items:
            return {
                "include_hosts": [],
                "exclude_hosts": [],
                "include_path_keywords": [],
                "exclude_path_keywords": self.default_exclude_keywords,
                "extensions": [],
            }

        host_counts = Counter(
            item.get("host", "").lower()
            for item in candidate_items
            if item.get("host")
        )
        extension_counts = Counter(
            item.get("extension", "").lower()
            for item in candidate_items
            if item.get("extension")
        )
        include_hosts = []
        if host_counts:
            top_host, top_count = host_counts.most_common(1)[0]
            if top_count / max(1, len(candidate_items)) >= 0.6:
                include_hosts = [top_host]

        extensions = [
            extension
            for extension, _count in extension_counts.most_common(4)
            if extension
        ]
        return {
            "include_hosts": include_hosts,
            "exclude_hosts": [],
            "include_path_keywords": [],
            "exclude_path_keywords": self.default_exclude_keywords,
            "extensions": extensions,
        }

    def _candidate_items(
        self,
        urls: list[str],
        media_type: str,
        discovery_stage: str,
    ) -> list[dict[str, str]]:
        items = []
        for media_url in unique_preserving_order(urls):
            parsed = urlparse(media_url)
            path = parsed.path or ""
            extension = ""
            if "." in path.rsplit("/", 1)[-1]:
                extension = "." + path.rsplit(".", 1)[-1].lower()
            items.append(
                {
                    "media_type": media_type,
                    "discovery_stage": discovery_stage,
                    "host": parsed.netloc,
                    "path": path,
                    "extension": extension,
                    "url": self._redact_url(media_url),
                }
            )
        return items

    def _redacted_url_list(self, urls: list[str]) -> list[str]:
        return [
            self._redact_url(media_url)
            for media_url in unique_preserving_order(urls)[: self.max_candidate_preview]
        ]

    def _redact_url(self, media_url: str) -> str:
        parsed = urlparse(media_url)
        if not parsed.query:
            return media_url
        redacted_pairs = []
        for key, value in parse_qsl(parsed.query, keep_blank_values=True):
            if SENSITIVE_QUERY_KEY_PATTERN.search(key):
                redacted_pairs.append((key, "[redacted]"))
            else:
                redacted_pairs.append((key, value))
        return urlunparse(parsed._replace(query=urlencode(redacted_pairs, doseq=True)))

    def _public_robots(self, robots_result: dict[str, Any]) -> dict[str, Any]:
        return {
            "allowed": bool(robots_result.get("allowed")),
            "robots_allowed": bool(robots_result.get("robots_allowed")),
            "robots_url": robots_result.get("robots_url"),
            "sitemap_urls": list(robots_result.get("sitemap_urls") or []),
            "message": robots_result.get("message"),
            "stage": robots_result.get("stage", "robots"),
        }

    def _page_title(self, soup: BeautifulSoup) -> str:
        if soup.title and soup.title.string:
            return soup.title.string.strip()[:160]
        meta_title = soup.find("meta", attrs={"property": "og:title"})
        if meta_title and meta_title.get("content"):
            return str(meta_title["content"]).strip()[:160]
        return ""
