from collections import deque
from typing import Callable, Iterator
from urllib.parse import parse_qs, urldefrag, urljoin, urlparse

from bs4 import BeautifulSoup


_NEXT_LABELS = {
    ">",
    "»",
    "›",
    "next",
    "next page",
    "下一页",
    "下一頁",
    "下页",
    "下頁",
    "后一页",
    "後一頁",
}
_PAGE_QUERY_KEYS = {
    "page",
    "p",
    "page_no",
    "pageno",
    "pageindex",
    "page_index",
    "offset",
    "start",
}


class PaginationPlanner:
    def discover(self, page_url: str, html: str) -> list[str]:
        if not html:
            return []

        page_origin = self._origin(page_url)
        current_url = self._normalize(page_url)
        soup = BeautifulSoup(html, "html.parser")
        discovered = []
        seen = set()

        for anchor in soup.find_all(["a", "link"], href=True):
            candidate = self._normalize(urljoin(page_url, anchor.get("href", "")))
            if (
                not candidate
                or candidate == current_url
                or self._origin(candidate) != page_origin
                or candidate in seen
                or not self._looks_like_pagination(anchor, candidate)
            ):
                continue
            seen.add(candidate)
            discovered.append(candidate)

        return discovered

    @staticmethod
    def _normalize(url: str) -> str:
        normalized, _fragment = urldefrag(url.strip())
        parsed = urlparse(normalized)
        if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
            return ""
        return normalized

    @staticmethod
    def _origin(url: str) -> tuple[str, str]:
        parsed = urlparse(url)
        return parsed.scheme.lower(), parsed.netloc.lower()

    def _looks_like_pagination(self, anchor, candidate_url: str) -> bool:
        rel_values = anchor.get("rel") or []
        if isinstance(rel_values, str):
            rel_values = rel_values.split()
        if any(str(value).lower() == "next" for value in rel_values):
            return True

        labels = {
            anchor.get_text(" ", strip=True).lower(),
            str(anchor.get("aria-label") or "").strip().lower(),
            str(anchor.get("title") or "").strip().lower(),
        }
        if labels & _NEXT_LABELS:
            return True

        parsed = urlparse(candidate_url)
        query_keys = {key.lower() for key in parse_qs(parsed.query, keep_blank_values=True)}
        has_page_query = bool(query_keys & _PAGE_QUERY_KEYS)
        text_is_page_number = anchor.get_text(strip=True).isdigit()
        parent_classes = " ".join(anchor.parent.get("class", [])) if anchor.parent else ""
        parent_id = str(anchor.parent.get("id", "")) if anchor.parent else ""
        in_pagination_container = any(
            token in f"{parent_classes} {parent_id}".lower()
            for token in ("pagination", "pager", "pages", "page-nav")
        )
        path_parts = [part.lower() for part in parsed.path.split("/") if part]
        has_page_path = any(
            part in {"page", "pages"}
            and index + 1 < len(path_parts)
            and path_parts[index + 1].isdigit()
            for index, part in enumerate(path_parts)
        )
        return has_page_path or (has_page_query and (text_is_page_number or in_pagination_container))


class PaginationNavigator:
    def __init__(
        self,
        config,
        fetch_html: Callable[[str], str],
        robots_checker,
        delay_callback: Callable[[], None],
    ):
        self.enabled = bool(config.get("crawler.pagination.enabled", False))
        if self.enabled:
            configured_max = int(config.get("crawler.pagination.max_pages"))
            hard_max = int(config.get("crawler.pagination.max_allowed_pages"))
            if configured_max <= 0 or hard_max <= 0:
                raise ValueError("crawler pagination page limits must be greater than zero.")
            self.max_pages = min(configured_max, hard_max)
        else:
            self.max_pages = 1
        self.fetch_html = fetch_html
        self.robots_checker = robots_checker
        self.delay_callback = delay_callback
        self.planner = PaginationPlanner()
        self.visited_urls: list[str] = []
        self.blocked_count = 0

    def iter_pages(self, start_url: str) -> Iterator[tuple[str, str]]:
        normalized_start = PaginationPlanner._normalize(start_url)
        pending = deque([normalized_start])
        scheduled = {normalized_start}

        while pending and len(self.visited_urls) < self.max_pages:
            page_url = pending.popleft()
            if self.visited_urls:
                robots_result = self.robots_checker.evaluate(page_url)
                if not robots_result.get("allowed"):
                    self.blocked_count += 1
                    continue
                self.delay_callback()

            html = self.fetch_html(page_url)
            if not html:
                continue

            self.visited_urls.append(page_url)
            yield page_url, html

            if not self.enabled:
                continue
            for candidate in self.planner.discover(page_url, html):
                if candidate in scheduled:
                    continue
                scheduled.add(candidate)
                pending.append(candidate)

    def diagnostics(self) -> dict:
        return {
            "pagination_enabled": self.enabled,
            "pages_visited": len(self.visited_urls),
            "page_urls": list(self.visited_urls),
            "pagination_blocked_count": self.blocked_count,
        }
