from __future__ import annotations

import re
from typing import Any, Optional
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from src.api.dependencies import get_db
from src.security.auth import require_admin_access


router = APIRouter()

PROFILE_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


class BrowserFallbackProfileOptions(BaseModel):
    enabled: Optional[bool] = None
    prefer_browser: Optional[bool] = None
    timeout_ms: Optional[int] = None
    wait_until: Optional[str] = None
    scroll_steps: Optional[int] = None
    scroll_pause_ms: Optional[int] = None
    stealth_mode: Optional[bool] = None
    auto_interact: Optional[bool] = None
    include_frames: Optional[bool] = None
    response_sniff_enabled: Optional[bool] = None
    max_candidate_attempts: Optional[int] = None
    click_steps: Optional[int] = None
    click_selectors: Optional[list[str]] = None


class PaginationProfileOptions(BaseModel):
    enabled: Optional[bool] = None
    max_pages: Optional[int] = None


class MediaFilterProfileOptions(BaseModel):
    include_hosts: Optional[list[str]] = None
    exclude_hosts: Optional[list[str]] = None
    include_path_keywords: Optional[list[str]] = None
    exclude_path_keywords: Optional[list[str]] = None
    extensions: Optional[list[str]] = None


class QualityFilterProfileOptions(BaseModel):
    enabled: Optional[bool] = None
    mode: Optional[str] = None
    min_width: Optional[int] = None
    min_height: Optional[int] = None
    max_aspect_ratio: Optional[float] = None
    blur_threshold: Optional[float] = None
    entropy_threshold: Optional[float] = None


class NetworkProfileOptions(BaseModel):
    max_redirects: Optional[int] = None
    max_html_bytes: Optional[int] = None
    max_image_bytes: Optional[int] = None
    max_video_bytes: Optional[int] = None


class ArchiveProfileOptions(BaseModel):
    metadata_enabled: Optional[bool] = None
    prefer_smallest_video: Optional[bool] = None
    max_candidate_files: Optional[int] = None


class CrawlerSiteProfileUpsertRequest(BaseModel):
    id: str
    label: str
    description: Optional[str] = ""
    domain: str
    source_page_url: Optional[str] = None
    preflight_summary: Optional[dict[str, Any]] = None
    browser_fallback: Optional[BrowserFallbackProfileOptions] = None
    pagination: Optional[PaginationProfileOptions] = None
    dom_selectors: Optional[list[str]] = None
    media_filters: Optional[MediaFilterProfileOptions] = None
    quality_filter: Optional[QualityFilterProfileOptions] = None
    network: Optional[NetworkProfileOptions] = None
    archive: Optional[ArchiveProfileOptions] = None


class CrawlerSiteProfileUpdateRequest(BaseModel):
    enabled: Optional[bool] = None


def _model_to_dict(model) -> dict:
    if not model:
        return {}
    if hasattr(model, "model_dump"):
        return model.model_dump(exclude_none=True)
    return model.dict(exclude_none=True)


def _normalize_profile_id(profile_id: str) -> str:
    normalized = str(profile_id or "").strip()
    if not PROFILE_ID_PATTERN.fullmatch(normalized):
        raise HTTPException(
            status_code=400,
            detail="Profile id must use 1-64 letters, digits, underscores, or hyphens.",
        )
    return normalized


def _normalize_domain(domain: str) -> str:
    raw = str(domain or "").strip()
    parsed = urlparse(raw if "://" in raw else f"https://{raw}")
    hostname = str(parsed.hostname or "").lower().rstrip(".")
    if not hostname:
        raise HTTPException(status_code=400, detail="Profile domain is required.")
    return hostname


def _sanitize_list(values: list[str] | None, *, max_items: int = 32) -> list[str]:
    if values is None:
        return []
    sanitized = []
    for value in values[:max_items]:
        item = str(value or "").strip()
        if item:
            sanitized.append(item)
    return sanitized


def _normalize_source_page_url(source_page_url: str | None) -> str | None:
    raw = str(source_page_url or "").strip()
    if not raw:
        return None
    parsed = urlparse(raw if "://" in raw else f"https://{raw}")
    if not parsed.hostname:
        raise HTTPException(status_code=400, detail="Source page URL must include a hostname.")
    return raw


def _sanitize_preflight_summary(summary: dict[str, Any] | None) -> dict[str, Any]:
    if not isinstance(summary, dict):
        return {}
    sanitized = {}
    for key, value in summary.items():
        normalized_key = str(key or "").strip()
        if not re.fullmatch(r"[A-Za-z0-9_:-]{1,64}", normalized_key):
            continue
        if isinstance(value, (str, int, float, bool)) or value is None:
            sanitized[normalized_key] = value
    return sanitized


def _build_profile_config(payload: CrawlerSiteProfileUpsertRequest) -> dict:
    config = {}
    source_page_url = _normalize_source_page_url(payload.source_page_url)
    if source_page_url:
        config["source_page_url"] = source_page_url
    preflight_summary = _sanitize_preflight_summary(payload.preflight_summary)
    if preflight_summary:
        config["preflight_summary"] = preflight_summary
    browser_fallback = _model_to_dict(payload.browser_fallback)
    if browser_fallback:
        config["browser_fallback"] = browser_fallback
    pagination = _model_to_dict(payload.pagination)
    if pagination:
        config["pagination"] = pagination
    dom_selectors = _sanitize_list(payload.dom_selectors, max_items=24)
    if dom_selectors:
        config["dom_selectors"] = dom_selectors
    media_filters = _model_to_dict(payload.media_filters)
    if media_filters:
        config["media_filters"] = media_filters
    quality_filter = _model_to_dict(payload.quality_filter)
    if quality_filter:
        config["quality_filter"] = quality_filter
    network = _model_to_dict(payload.network)
    if network:
        config["network"] = network
    archive = _model_to_dict(payload.archive)
    if archive:
        config["archive"] = archive
    return config


@router.get("/crawler-site-profiles")
async def list_crawler_site_profiles(request: Request, include_disabled: bool = False):
    db = get_db(request)
    return db.list_crawler_site_profiles(include_disabled=include_disabled)


@router.post("/crawler-site-profiles", dependencies=[Depends(require_admin_access)])
async def upsert_crawler_site_profile(
    payload: CrawlerSiteProfileUpsertRequest,
    request: Request,
):
    db = get_db(request)
    profile_id = _normalize_profile_id(payload.id)
    domain = _normalize_domain(payload.domain)
    label = str(payload.label or "").strip() or profile_id
    profile = db.upsert_crawler_site_profile(
        profile_id=profile_id,
        label=label,
        description=str(payload.description or "").strip(),
        domain=domain,
        config=_build_profile_config(payload),
        source="preflight",
    )
    return profile


@router.patch("/crawler-site-profiles/{profile_id}", dependencies=[Depends(require_admin_access)])
async def update_crawler_site_profile(
    profile_id: str,
    payload: CrawlerSiteProfileUpdateRequest,
    request: Request,
):
    db = get_db(request)
    normalized_id = _normalize_profile_id(profile_id)
    if payload.enabled is None:
        raise HTTPException(status_code=400, detail="No supported update fields were provided.")
    profile = db.set_crawler_site_profile_enabled(normalized_id, payload.enabled)
    if not profile:
        raise HTTPException(status_code=404, detail="Crawler site profile not found.")
    return profile


@router.delete("/crawler-site-profiles/{profile_id}", dependencies=[Depends(require_admin_access)])
async def delete_crawler_site_profile(profile_id: str, request: Request):
    db = get_db(request)
    normalized_id = _normalize_profile_id(profile_id)
    deleted = db.delete_crawler_site_profile(normalized_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Crawler site profile not found.")
    return {"status": "deleted", "id": normalized_id}
