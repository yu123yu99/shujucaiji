import time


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
                page = context.new_page()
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
