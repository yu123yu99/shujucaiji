from __future__ import annotations

from dataclasses import dataclass
from src.crawler.media_url_extractor import unique_preserving_order


@dataclass(frozen=True)
class BrowserCandidateSet:
    dom_candidates: list[str]
    sniffed_media_candidates: list[str]
    resource_candidates: list[str]
    resource_urls: list[str]

    def combined_candidates(self) -> list[str]:
        return unique_preserving_order(
            [
                *self.dom_candidates,
                *self.sniffed_media_candidates,
                *self.resource_candidates,
            ]
        )


def build_browser_probe_diagnostics(
    candidate_set: BrowserCandidateSet,
    *,
    preview_limit: int,
) -> dict:
    preview_items = []
    seen_urls = set()
    for source, urls in (
        ("rendered_dom", candidate_set.dom_candidates),
        ("sniffed_media", candidate_set.sniffed_media_candidates),
        ("network_resource", candidate_set.resource_candidates),
    ):
        for url in urls:
            if url in seen_urls:
                continue
            seen_urls.add(url)
            preview_items.append({"url": url, "source": source})
            if len(preview_items) >= preview_limit:
                break
        if len(preview_items) >= preview_limit:
            break

    return {
        "enabled": True,
        "status": "completed",
        "resource_count": len(unique_preserving_order(candidate_set.resource_urls)),
        "dom_candidate_count": len(unique_preserving_order(candidate_set.dom_candidates)),
        "sniffed_media_count": len(
            unique_preserving_order(candidate_set.sniffed_media_candidates)
        ),
        "resource_candidate_count": len(
            unique_preserving_order(candidate_set.resource_candidates)
        ),
        "candidate_count": len(candidate_set.combined_candidates()),
        "candidate_preview": preview_items,
    }


def browser_probe_not_used(enabled: bool) -> dict:
    return {
        "enabled": bool(enabled),
        "status": "not_used",
        "resource_count": 0,
        "dom_candidate_count": 0,
        "sniffed_media_count": 0,
        "resource_candidate_count": 0,
        "candidate_count": 0,
        "candidate_preview": [],
    }


def browser_probe_unavailable(message: str) -> dict:
    diagnostics = browser_probe_not_used(True)
    diagnostics.update({"status": "unavailable", "message": message})
    return diagnostics
