import urllib.robotparser
from urllib.parse import urlparse

from src.security.http_client import SafeHttpClient, read_text_limited


def _as_bool(value, default: bool) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() not in {"0", "false", "no", "off"}
    return bool(value)


def _extract_sitemap_urls(robots_text: str) -> list[str]:
    urls = []
    for line in str(robots_text or "").splitlines():
        cleaned = line.strip()
        if not cleaned or cleaned.startswith("#"):
            continue
        key, separator, value = cleaned.partition(":")
        if not separator or key.strip().lower() != "sitemap":
            continue
        sitemap_url = value.split("#", 1)[0].strip()
        if sitemap_url and sitemap_url not in urls:
            urls.append(sitemap_url)
    return urls


class RobotsComplianceChecker:
    def __init__(self, config, http_client: SafeHttpClient = None):
        self.config = config
        self.http_client = http_client or SafeHttpClient(config)

    def evaluate(self, url: str) -> dict:
        if not _as_bool(self.config.get("crawler.respect_robots_txt"), True):
            return {
                "allowed": True,
                "robots_allowed": True,
                "sitemap_urls": [],
                "stage": "robots",
                "message": "robots.txt check is disabled by configuration.",
            }

        parsed = urlparse(str(url))
        robots_url = f"{parsed.scheme}://{parsed.netloc}/robots.txt"
        user_agent = (
            self.config.get("crawler.robots_user_agent")
            or self.config.get("crawler.headers", {}).get("User-Agent")
            or "*"
        )

        try:
            response = self.http_client.get(
                robots_url,
                headers={"User-Agent": user_agent},
                timeout=self.config.get("crawler.timeout_seconds", 15),
                stream=True,
            )
            if response.status_code == 404:
                response.close()
                return {
                    "allowed": True,
                    "robots_allowed": True,
                    "sitemap_urls": [],
                    "robots_url": robots_url,
                    "stage": "robots",
                    "message": "No robots.txt file was found; continuing with configured crawl limits.",
                }
            if response.status_code != 200:
                response.close()
                return self._robots_unavailable_result(robots_url, response.status_code)

            try:
                robots_text = read_text_limited(
                    response,
                    chunk_size=int(self.config.get("crawler.download_chunk_size")),
                    max_bytes=int(self.config.get("crawler.security.max_html_bytes")),
                )
            finally:
                response.close()

            parser = urllib.robotparser.RobotFileParser()
            parser.set_url(robots_url)
            parser.parse(robots_text.splitlines())
            sitemap_urls = _extract_sitemap_urls(robots_text)
            allowed = parser.can_fetch(user_agent, url)
            if allowed:
                return {
                    "allowed": True,
                    "robots_allowed": True,
                    "sitemap_urls": sitemap_urls,
                    "robots_url": robots_url,
                    "stage": "robots",
                    "message": "robots.txt allows this crawl target.",
                }
            return {
                "allowed": False,
                "robots_allowed": False,
                "sitemap_urls": sitemap_urls,
                "robots_url": robots_url,
                "stage": "robots",
                "message": "robots.txt disallows this crawler path.",
            }
        except Exception as exc:
            return self._robots_unavailable_result(robots_url, error=str(exc))

    def _robots_unavailable_result(self, robots_url: str, status_code: int = None, error: str = None) -> dict:
        fail_closed = _as_bool(self.config.get("crawler.robots_fail_closed"), False)
        message = "robots.txt could not be verified."
        if status_code is not None:
            message = f"robots.txt could not be verified; HTTP status {status_code}."
        if error:
            message = f"robots.txt could not be verified: {error}"

        return {
            "allowed": not fail_closed,
            "robots_allowed": not fail_closed,
            "sitemap_urls": [],
            "robots_url": robots_url,
            "stage": "robots",
            "message": message,
        }
