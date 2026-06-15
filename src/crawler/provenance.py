from typing import Any


def build_crawl_asset(
    media_type: str,
    source_page_url: str,
    source_url: str,
    local_path: str,
    discovery_stage: str,
) -> dict[str, str]:
    return {
        "media_type": media_type,
        "source_page_url": source_page_url,
        "source_url": source_url,
        "local_path": local_path,
        "discovery_stage": discovery_stage,
    }


def summarize_crawl_assets(assets: list[dict[str, Any]]) -> dict[str, Any]:
    source_urls = [
        asset.get("source_url")
        for asset in assets
        if asset.get("source_url")
    ]
    return {
        "source_count": len(source_urls),
        "source_url_preview": source_urls[:3],
    }
