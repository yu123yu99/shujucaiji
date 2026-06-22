from dataclasses import dataclass, field
from typing import Callable


@dataclass
class CrawlExecutionResult:
    saved_paths: list[str] = field(default_factory=list)
    successful_stage: str | None = None
    browser_attempted: bool = False
    static_error: str | None = None
    browser_error: str | None = None


def execute_crawl_strategy(
    *,
    static_attempt: Callable[[], list[str]],
    browser_attempt: Callable[[], list[str]],
    browser_enabled: bool,
    prefer_browser: bool,
    browser_error_type: type[Exception],
) -> CrawlExecutionResult:
    result = CrawlExecutionResult()
    attempts = ["browser", "static"] if prefer_browser and browser_enabled else ["static", "browser"]

    for stage in attempts:
        if stage == "browser":
            if not browser_enabled:
                continue
            result.browser_attempted = True
            try:
                saved_paths = browser_attempt()
            except browser_error_type as exc:
                result.browser_error = str(exc)
                continue
            if saved_paths:
                result.saved_paths = saved_paths
                result.successful_stage = "browser"
                return result
            continue

        try:
            saved_paths = static_attempt()
        except Exception as exc:
            result.static_error = str(exc)
            continue
        if saved_paths:
            result.saved_paths = saved_paths
            result.successful_stage = "download"
            return result

    return result
