import re
import time

from src.crawler.media_url_extractor import collect_embedded_media_urls

from src.crawler.request_credentials import (
    playwright_cookie_objects,
    playwright_storage_state,
    scoped_request_headers,
)


def _as_bool(value, default: bool) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() not in {"0", "false", "no", "off"}
    return bool(value)


class BrowserRendererError(RuntimeError):
    pass


class BrowserRendererUnavailable(BrowserRendererError):
    pass


class BrowserRendererFailed(BrowserRendererError):
    pass


def _media_extensions(config) -> set[str]:
    image_extensions = config.get("crawler.allowed_image_extensions", []) or []
    video_extensions = config.get("crawler.allowed_video_extensions", []) or []
    return {
        str(extension).lower()
        for extension in [*image_extensions, *video_extensions]
        if str(extension).strip()
    }


def _media_type_from_content_type(content_type: str) -> str | None:
    normalized = str(content_type or "").split(";", 1)[0].strip().lower()
    if normalized.startswith("image/"):
        return "image"
    if normalized.startswith("video/") or normalized in {
        "application/vnd.apple.mpegurl",
        "application/x-mpegurl",
    }:
        return "video"
    return None


class PlaywrightBrowserRenderer:
    def __init__(self, config):
        self.config = config
        self._ephemeral_cookies: list[dict] = []

    def is_enabled(self) -> bool:
        return _as_bool(self.config.get("crawler.browser_fallback.enabled"), False)

    def ephemeral_cookies(self) -> list[dict]:
        return [dict(cookie) for cookie in self._ephemeral_cookies]

    def _capture_ephemeral_cookies(self, context, url: str) -> None:
        if not _as_bool(
            self.config.get("crawler.browser_fallback.capture_session_cookies"),
            True,
        ):
            self._ephemeral_cookies = []
            return
        cookie_reader = getattr(context, "cookies", None)
        if not callable(cookie_reader):
            self._ephemeral_cookies = []
            return
        try:
            self._ephemeral_cookies = [
                dict(cookie) for cookie in (cookie_reader([url]) or [])
                if isinstance(cookie, dict)
            ]
        except Exception:
            self._ephemeral_cookies = []

    @staticmethod
    def _bounded_response_text(response, max_bytes: int) -> tuple[str | None, bool]:
        raw_content_length = response.headers.get("content-length")
        if raw_content_length:
            try:
                if int(raw_content_length) > max_bytes:
                    return None, True
            except (TypeError, ValueError):
                pass
        text_content = response.text()
        if len(text_content.encode("utf-8")) > max_bytes:
            return None, True
        return text_content, False

    def _capture_embedded_images(self, page) -> list[dict[str, str]]:
        if not _as_bool(
            self.config.get("crawler.browser_fallback.capture_embedded_images"),
            True,
        ):
            return []
        max_bytes = int(
            self.config.get(
                "crawler.browser_fallback.max_embedded_image_bytes",
                10485760,
            )
        )
        max_items = int(
            self.config.get("crawler.browser_fallback.max_embedded_images", 16)
        )
        try:
            captured = page.evaluate(
                """async ({ maxBytes, maxItems }) => {
                    const sources = Array.from(document.images)
                        .map((image) => image.currentSrc || image.src || '')
                        .filter((source) => source.startsWith('data:image/') || source.startsWith('blob:'));
                    const results = [];
                    for (const source of sources) {
                        if (results.length >= maxItems) break;
                        if (source.startsWith('data:image/')) {
                            if (source.length <= (maxBytes * 2) + 512) {
                                results.push({ source_url: source.slice(0, 128), data_url: source });
                            }
                            continue;
                        }
                        try {
                            const response = await fetch(source);
                            const blob = await response.blob();
                            if (!blob.type.startsWith('image/') || blob.size > maxBytes) continue;
                            const dataUrl = await new Promise((resolve, reject) => {
                                const reader = new FileReader();
                                reader.onload = () => resolve(reader.result);
                                reader.onerror = reject;
                                reader.readAsDataURL(blob);
                            });
                            if (typeof dataUrl === 'string' && dataUrl.length <= (maxBytes * 2) + 512) {
                                results.push({ source_url: source, data_url: dataUrl });
                            }
                        } catch (_) {}
                    }
                    return results;
                }""",
                {"maxBytes": max_bytes, "maxItems": max_items},
            )
        except Exception:
            return []

        results = []
        max_encoded_length = (max_bytes * 2) + 512
        for item in captured or []:
            if len(results) >= max_items or not isinstance(item, dict):
                break
            data_url = str(item.get("data_url") or "")
            if not data_url.startswith("data:image/"):
                continue
            if len(data_url) > max_encoded_length:
                continue
            results.append(
                {
                    "source_url": str(item.get("source_url") or "embedded"),
                    "data_url": data_url,
                }
            )
        return results

    def _merge_frame_html(self, page, main_html: str) -> str:
        if not _as_bool(
            self.config.get("crawler.browser_fallback.include_frames"),
            False,
        ):
            return main_html

        fragments = [main_html]
        main_frame = getattr(page, "main_frame", None)
        for frame in getattr(page, "frames", []) or []:
            if frame is main_frame:
                continue
            try:
                frame_html = frame.content()
            except Exception:
                continue
            if frame_html:
                fragments.append(frame_html)
        return "\n".join(fragments)

    def _inject_playwright_cookies(self, context, url: str):
        playwright_cookies = playwright_cookie_objects(self.config, url)
        if playwright_cookies:
            context.add_cookies(playwright_cookies)

    def _install_scoped_request_headers(self, page):
        if not self.config.get("crawler.request_headers"):
            return

        def route_request(route, request):
            headers = scoped_request_headers(self.config, request.url)
            if not headers:
                route.continue_()
                return
            route.continue_(headers={**request.headers, **headers})

        page.route("**/*", route_request)

    def _apply_stealth(self, page):
        stealth_enabled = _as_bool(self.config.get("crawler.browser_fallback.stealth_mode"), True)
        if not stealth_enabled:
            return

        try:
            from playwright_stealth import stealth_sync
            stealth_sync(page)
        except (ImportError, Exception):
            pass

        # 无论 playwright_stealth 是否成功，都多加一层坚固的手动 Polyfill 伪装，混淆 webdriver 属性
        page.add_init_script("""
            Object.defineProperty(navigator, 'webdriver', { get: () => undefined });
            window.chrome = {
                runtime: {},
                loadTimes: function() {},
                csi: function() {}
            };
            Object.defineProperty(navigator, 'languages', { get: () => ['zh-CN', 'zh', 'en'] });
            const getParameter = WebGLRenderingContext.prototype.getParameter;
            WebGLRenderingContext.prototype.getParameter = function(parameter) {
                if (parameter === 37445) return 'Intel Inc.';
                if (parameter === 37446) return 'Intel(R) Iris(R) Xe Graphics';
                return getParameter.call(this, parameter);
            };
            Object.defineProperty(navigator, 'plugins', {
                get: () => [1, 2, 3, 4, 5]
            });
            if (navigator.webdriver === true) {
                delete navigator.__proto__.webdriver;
            }
        """)

    def _build_context_options(
        self,
        url: str,
        user_agent: str | None,
    ) -> dict:
        context_options = {}
        if user_agent:
            context_options["user_agent"] = user_agent
        storage_state = playwright_storage_state(self.config, url)
        if storage_state:
            context_options["storage_state"] = storage_state

        # 配置真实的屏幕视口大小，消除默认 Headless 的特征尺寸限制
        w = self.config.get("crawler.browser_fallback.viewport_width")
        h = self.config.get("crawler.browser_fallback.viewport_height")
        if w and h:
            context_options["viewport"] = {"width": int(w), "height": int(h)}

        # 配置本地语言设置，防御服务端语言检测特征
        locale = self.config.get("crawler.browser_fallback.locale")
        if locale:
            context_options["locale"] = str(locale)

        # 模拟真实的本地时区，防御服务器端时区与网络归属时区比对的阻断
        tz = self.config.get("crawler.browser_fallback.timezone_id")
        if tz:
            context_options["timezone_id"] = str(tz)

        # 代理设置自适应下发
        proxy_enabled = _as_bool(self.config.get("crawler.browser_fallback.proxy.enabled"), False)
        if proxy_enabled:
            server = self.config.get("crawler.browser_fallback.proxy.server")
            if server:
                proxy_config = {"server": server}
                username = self.config.get("crawler.browser_fallback.proxy.username")
                password = self.config.get("crawler.browser_fallback.proxy.password")
                if username:
                    proxy_config["username"] = username
                if password:
                    proxy_config["password"] = password
                context_options["proxy"] = proxy_config

        return context_options

    def render(self, url: str) -> dict:
        if not self.is_enabled():
            raise BrowserRendererUnavailable("Browser fallback is disabled by configuration.")
        self._ephemeral_cookies = []

        try:
            from playwright.sync_api import sync_playwright
        except ImportError as exc:
            raise BrowserRendererUnavailable("Playwright is not installed in this Python environment.") from exc

        timeout_ms = int(self.config.get("crawler.browser_fallback.timeout_ms", 15000))
        wait_until = self.config.get("crawler.browser_fallback.wait_until", "networkidle")
        scroll_steps = int(self.config.get("crawler.browser_fallback.scroll_steps", 3))
        scroll_pause_ms = int(self.config.get("crawler.browser_fallback.scroll_pause_ms", 250))
        user_agent = (self.config.get("crawler.headers", {}) or {}).get("User-Agent")
        launch_options = self._build_launch_options()

        # 智能真机交互与拦截嗅探参数，从全局配置动态读取
        auto_interact = _as_bool(self.config.get("crawler.browser_fallback.auto_interact"), True)
        click_steps = int(self.config.get("crawler.browser_fallback.click_steps", 2))
        click_selectors = self.config.get("crawler.browser_fallback.click_selectors", [])
        response_sniff_enabled = _as_bool(self.config.get("crawler.browser_fallback.response_sniff_enabled"), True)
        sniff_mime_types = self.config.get("crawler.browser_fallback.sniff_mime_types", ["application/json", "text/plain", "application/javascript"])
        max_sniff_body_bytes = int(
            self.config.get("crawler.browser_fallback.max_sniff_body_bytes", 1048576)
        )

        url_pattern = re.compile(r'https?://[^\s"\',;<>\\{}|\[\]\^`]+')
        media_extensions = _media_extensions(self.config)

        resource_urls = []
        media_urls = {"image": [], "video": []}
        unique_resources = set()
        unique_media = {"image": set(), "video": set()}
        sniffed_body_count = 0
        skipped_oversize_body_count = 0

        def handle_response(response):
            nonlocal sniffed_body_count, skipped_oversize_body_count
            try:
                resp_url = response.url
                if resp_url not in unique_resources:
                    unique_resources.add(resp_url)
                    resource_urls.append(resp_url)

                # 嗅探 API 返回的 JSON 或 JavaScript/Text 文本以捕获隐藏的媒体 URL
                if response_sniff_enabled and 200 <= response.status < 300:
                    content_type = response.headers.get("content-type", "").lower()
                    media_type = _media_type_from_content_type(content_type)
                    if media_type and resp_url not in unique_media[media_type]:
                        unique_media[media_type].add(resp_url)
                        media_urls[media_type].append(resp_url)
                    if any(mime in content_type for mime in sniff_mime_types):
                        text_content, was_oversize = self._bounded_response_text(
                            response,
                            max_sniff_body_bytes,
                        )
                        if was_oversize:
                            skipped_oversize_body_count += 1
                            return
                        if text_content:
                            sniffed_body_count += 1
                            for link in url_pattern.findall(text_content):
                                cleaned = link.strip().rstrip(".)},]\\'\"")
                                if cleaned not in unique_resources:
                                    unique_resources.add(cleaned)
                                    resource_urls.append(cleaned)
                            for media_url in collect_embedded_media_urls(
                                resp_url,
                                text_content,
                                media_extensions,
                            ):
                                if media_url not in unique_resources:
                                    unique_resources.add(media_url)
                                    resource_urls.append(media_url)
            except Exception:
                pass

        def run_interactions(page):
            for step in range(max(0, click_steps)):
                clicked_any = False

                # 1. 尝试点击自定义 CSS 选择器元素
                for sel in click_selectors:
                    try:
                        if page.locator(sel).first.is_visible():
                            page.click(sel, timeout=2000)
                            clicked_any = True
                    except Exception:
                        pass

                # 2. 智能探索页面加载与下一页按钮
                if auto_interact and not clicked_any:
                    try:
                        js_clicked = page.evaluate("""() => {
                           const els = Array.from(document.querySelectorAll('button, a, div[role="button"], [class*="more" i]'));
                           const keywords = ['加载更多', 'load more', 'show more', '下一页', 'next page', '点击加载', '查看更多', 'more results'];
                           for (const kw of keywords) {
                             const found = els.find(el => {
                               const text = (el.textContent || '').trim().toLowerCase();
                               return text.includes(kw);
                             });
                             if (found) {
                               try {
                                 found.click();
                                 return true;
                               } catch(e) {}
                             }
                           }
                           return false;
                        }""")
                        if js_clicked:
                            clicked_any = True
                    except Exception:
                        pass

                if clicked_any:
                    try:
                        page.wait_for_load_state("networkidle", timeout=3000)
                    except Exception:
                        time.sleep(max(0, scroll_pause_ms) / 1000)

        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(**launch_options)
                try:
                    context_kwargs = self._build_context_options(url, user_agent)
                    context = browser.new_context(**context_kwargs)
                    self._inject_playwright_cookies(context, url)
                    page = context.new_page()
                    self._install_scoped_request_headers(page)
                    self._apply_stealth(page)

                    page.on("response", handle_response)
                    page.goto(url, wait_until=wait_until, timeout=timeout_ms)

                    for _ in range(max(0, scroll_steps)):
                        page.evaluate("window.scrollBy(0, Math.max(document.body.scrollHeight, window.innerHeight))")
                        time.sleep(max(0, scroll_pause_ms) / 1000)
                        run_interactions(page)

                    html = self._merge_frame_html(page, page.content())
                    embedded_images = self._capture_embedded_images(page)
                    self._capture_ephemeral_cookies(context, url)
                    context.close()
                finally:
                    browser.close()
        except BrowserRendererError:
            raise
        except Exception as exc:
            raise BrowserRendererFailed(str(exc)) from exc

        return {
            "html": html,
            "resource_urls": resource_urls,
            "media_urls": media_urls,
            "embedded_images": embedded_images,
            "sniffed_body_count": sniffed_body_count,
            "skipped_oversize_body_count": skipped_oversize_body_count,
        }

    def _build_launch_options(self) -> dict:
        options = {
            "headless": True,
            "args": [
                "--disable-dev-shm-usage",
                "--no-sandbox",
                "--disable-blink-features=AutomationControlled",
                "--excludeSwitches=enable-automation",
            ],
        }
        executable_path = self.config.get(
            "crawler.browser_fallback.executable_path"
        )
        channel = self.config.get("crawler.browser_fallback.channel")
        if executable_path:
            options["executable_path"] = executable_path
        elif channel:
            options["channel"] = channel
        return options
