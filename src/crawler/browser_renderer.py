import time
from urllib.parse import urlparse


def _as_bool(value, default: bool) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() not in {"0", "false", "no", "off"}
    return bool(value)


class BrowserRendererUnavailable(RuntimeError):
    pass


class PlaywrightBrowserRenderer:
    def __init__(self, config):
        self.config = config

    def is_enabled(self) -> bool:
        return _as_bool(self.config.get("crawler.browser_fallback.enabled"), False)

    def _inject_playwright_cookies(self, context, url: str):
        parsed_url = urlparse(url)
        domain = parsed_url.netloc

        req_cookies = self.config.get("crawler.request_cookies")
        playwright_cookies = []
        if req_cookies:
            if isinstance(req_cookies, dict):
                for k, v in req_cookies.items():
                    playwright_cookies.append({
                        "name": k,
                        "value": str(v),
                        "domain": domain,
                        "path": "/"
                    })
            elif isinstance(req_cookies, list):
                for c in req_cookies:
                    if isinstance(c, dict) and "name" in c and "value" in c:
                        cookie_obj = {
                            "name": c["name"],
                            "value": str(c["value"]),
                            "domain": c.get("domain") or domain,
                            "path": c.get("path") or "/"
                        }
                        playwright_cookies.append(cookie_obj)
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
                        cookie_obj = {
                            "name": c["name"],
                            "value": str(c["value"]),
                            "domain": c.get("domain") or domain,
                            "path": c.get("path") or "/"
                        }
                        playwright_cookies.append(cookie_obj)

        if playwright_cookies:
            context.add_cookies(playwright_cookies)

    def _apply_stealth(self, page):
        stealth_enabled = _as_bool(self.config.get("crawler.browser_fallback.stealth_mode"), True)
        if not stealth_enabled:
            return

        try:
            from playwright_stealth import stealth_sync
            stealth_sync(page)
        except (ImportError, Exception):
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
                    if (parameter === 37445) {
                        return 'Intel Inc.';
                    }
                    if (parameter === 37446) {
                        return 'Intel(R) Iris(R) Xe Graphics';
                    }
                    return getParameter.call(this, parameter);
                };
                Object.defineProperty(navigator, 'plugins', {
                    get: () => [1, 2, 3, 4, 5]
                });
            """)

    def render(self, url: str) -> dict:
        if not self.is_enabled():
            raise BrowserRendererUnavailable("Browser fallback is disabled by configuration.")

        try:
            from playwright.sync_api import sync_playwright
        except ImportError as exc:
            raise BrowserRendererUnavailable("Playwright is not installed in this Python environment.") from exc

        timeout_ms = int(self.config.get("crawler.browser_fallback.timeout_ms", 15000))
        wait_until = self.config.get("crawler.browser_fallback.wait_until", "networkidle")
        scroll_steps = int(self.config.get("crawler.browser_fallback.scroll_steps", 3))
        scroll_pause_ms = int(self.config.get("crawler.browser_fallback.scroll_pause_ms", 250))
        user_agent = (self.config.get("crawler.headers", {}) or {}).get("User-Agent")
        launch_args = ["--disable-dev-shm-usage", "--no-sandbox"]

        resource_urls = []
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True, args=launch_args)
            try:
                context_kwargs = {}
                if user_agent:
                    context_kwargs["user_agent"] = user_agent
                context = browser.new_context(**context_kwargs)
                self._inject_playwright_cookies(context, url)
                page = context.new_page()
                self._apply_stealth(page)
                page.on("response", lambda response: resource_urls.append(response.url))
                page.goto(url, wait_until=wait_until, timeout=timeout_ms)
                for _ in range(max(0, scroll_steps)):
                    page.evaluate("window.scrollBy(0, Math.max(document.body.scrollHeight, window.innerHeight))")
                    time.sleep(max(0, scroll_pause_ms) / 1000)
                html = page.content()
                context.close()
            finally:
                browser.close()

        return {
            "html": html,
            "resource_urls": resource_urls,
        }
