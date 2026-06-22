import datetime
import os
import uuid
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field
from typing import Any, Literal, Optional
from urllib.parse import urlparse
from src.api.dependencies import get_config, get_db
from src.assets.catalog import (
    AssetConflictError,
    AssetNotFoundError,
    AssetValidationError,
)
from src.assets.crawl_registration import CrawlAssetRegistrationService
from src.crawler.image_crawler import GeneralImageCrawler
from src.crawler.manifest import CrawlManifestWriter
from src.crawler.request_config import RequestScopedConfig
from src.crawler.credential_profiles import (
    CrawlerCredentialProfileError,
    resolve_crawler_credential_profile,
)
from src.crawler.site_profiles import (
    CrawlerSiteProfileError,
    build_site_profile_overrides,
    resolve_crawler_site_profile,
)
from src.crawler.session_vault import (
    CrawlerSessionVault,
    CrawlerSessionVaultError,
)
from src.crawler.site_preflight import SiteCapabilityAnalyzer
from src.crawler.video_crawler import GeneralVideoCrawler
from src.crawler.queue_worker import CrawlerQueueWorker

router = APIRouter()

# --- 请求数据模型（Pydantic 验证） ---
class BrowserFallbackOptions(BaseModel):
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


class ExternalResolverOptions(BaseModel):
    mode: Optional[Literal["auto", "off"]] = None
    quality: Optional[Literal["balanced", "best", "compact"]] = None
    max_height: Optional[int] = Field(default=None, gt=0, le=4320)
    allow_separate_av: Optional[bool] = None


class PaginationOptions(BaseModel):
    enabled: Optional[bool] = None
    max_pages: Optional[int] = None


class SourceGovernanceOptions(BaseModel):
    authorization_status: Optional[str] = None
    intended_use: Optional[str] = None
    terms_url: Optional[str] = None
    notes: Optional[str] = None


class MediaFilterOptions(BaseModel):
    include_hosts: Optional[list[str]] = None
    exclude_hosts: Optional[list[str]] = None
    include_path_keywords: Optional[list[str]] = None
    exclude_path_keywords: Optional[list[str]] = None
    extensions: Optional[list[str]] = None


class CrawlRequest(BaseModel):
    url: str
    workspace_id: Optional[str] = None
    site_profile: Optional[str] = None
    credential_profile: Optional[str] = None
    session_profile: Optional[str] = None
    browser_fallback: Optional[BrowserFallbackOptions] = None
    resolver_options: Optional[ExternalResolverOptions] = None
    pagination: Optional[PaginationOptions] = None
    cookies: Optional[list[dict]] = None
    dom_selectors: Optional[list[str]] = None
    media_filters: Optional[MediaFilterOptions] = None
    source_governance: Optional[SourceGovernanceOptions] = None


class CrawlVideoRequest(CrawlRequest):
    auto_extract: bool = False
    sample_rate: float = 1.0
    method: str = "fps"
    motion_threshold: float = 5.0
    auto_prelabel: bool = True
    scene_threshold: float = 0.5
    auto_caption: bool = False
    auto_vqa: bool = False
    vqa_question: Optional[str] = None


class CrawlPreflightRequest(CrawlRequest):
    media_type: Optional[str] = "image"


class CrawlDiscoverRequest(CrawlRequest):
    media_type: str = "image"
    max_links: Optional[int] = None
    same_host_only: bool = True
    include_seed: bool = True


class CrawlBatchRequest(BaseModel):
    urls: list[str]
    media_type: str = "image"
    workspace_id: Optional[str] = None
    site_profile: Optional[str] = None
    credential_profile: Optional[str] = None
    session_profile: Optional[str] = None
    browser_fallback: Optional[BrowserFallbackOptions] = None
    resolver_options: Optional[ExternalResolverOptions] = None
    pagination: Optional[PaginationOptions] = None
    cookies: Optional[list[dict]] = None
    dom_selectors: Optional[list[str]] = None
    media_filters: Optional[MediaFilterOptions] = None
    source_governance: Optional[SourceGovernanceOptions] = None
    auto_extract: bool = False
    sample_rate: float = 1.0
    method: str = "fps"
    motion_threshold: float = 5.0
    auto_prelabel: bool = True
    scene_threshold: float = 0.5
    auto_caption: bool = False
    auto_vqa: bool = False
    vqa_question: Optional[str] = None


class CrawlJobRetryBatchRequest(BaseModel):
    job_ids: list[str]
# --- 辅助方法 ---
# --- 接口实现 ---

def _run_crawler_with_diagnostics(crawler, url: str) -> dict:
    if hasattr(crawler, "crawl_with_diagnostics"):
        return crawler.crawl_with_diagnostics(url)
    saved_paths = crawler.crawl(url)
    return {
        "saved_paths": saved_paths,
        "diagnostics": {
            "status": "success" if saved_paths else "empty",
            "stage": "download" if saved_paths else "extract",
            "message": f"Downloaded {len(saved_paths)} asset(s)." if saved_paths else "No downloadable assets were found.",
            "saved_count": len(saved_paths),
        },
    }


def _applied_site_profile_metadata(runtime_config) -> dict | None:
    applied_profile = runtime_config.get("crawler.applied_site_profile")
    return applied_profile if isinstance(applied_profile, dict) else None


def _attach_applied_site_profile(target: dict, runtime_config) -> None:
    applied_profile = _applied_site_profile_metadata(runtime_config)
    if applied_profile:
        target["applied_site_profile"] = applied_profile


def _build_crawler_config(
    base_config,
    target_url: str,
    db=None,
    site_profile: str | None = None,
    credential_profile: str | None = None,
    session_profile: str | None = None,
    browser_fallback: BrowserFallbackOptions | None = None,
    pagination: PaginationOptions | None = None,
    cookies: list[dict] | None = None,
    dom_selectors: list[str] | None = None,
    media_filters: MediaFilterOptions | None = None,
    resolver_options: ExternalResolverOptions | None = None,
):
    profile = resolve_crawler_site_profile(
        base_config,
        site_profile,
        db=db,
        target_url=target_url,
    )
    overrides = build_site_profile_overrides(profile)
    if profile:
        profile_id = str(profile.get("id") or "").strip()
        if profile_id:
            overrides["crawler.applied_site_profile"] = {
                "id": profile_id,
                "label": str(profile.get("label") or profile_id),
                "domain": str(profile.get("domain") or ""),
                "source": str(profile.get("source") or "config"),
                "auto_applied": not bool(str(site_profile or "").strip()),
            }
    credentials = resolve_crawler_credential_profile(
        base_config,
        credential_profile,
        target_url,
    )
    if credentials:
        overrides["crawler.request_cookies"] = credentials["cookies"]
        overrides["crawler.request_headers"] = credentials["headers"]
        overrides["crawler.request_credential_allowed_domains"] = credentials[
            "allowed_domains"
        ]
    if session_profile:
        if db is None:
            raise CrawlerSessionVaultError(
                "A database connection is required for crawler session profiles."
            )
        vault = CrawlerSessionVault(base_config, db)
        storage_state = vault.load_for_target(session_profile, target_url)
        session_metadata = vault.get_public_profile(session_profile)
        overrides["crawler.request_storage_state"] = storage_state
        overrides["crawler.request_session_allowed_domains"] = session_metadata[
            "allowed_domains"
        ]
    if browser_fallback:
        fb_field_to_config_key = {
            "enabled": "crawler.browser_fallback.enabled",
            "prefer_browser": "crawler.browser_fallback.prefer_browser",
            "timeout_ms": "crawler.browser_fallback.timeout_ms",
            "wait_until": "crawler.browser_fallback.wait_until",
            "scroll_steps": "crawler.browser_fallback.scroll_steps",
            "scroll_pause_ms": "crawler.browser_fallback.scroll_pause_ms",
            "stealth_mode": "crawler.browser_fallback.stealth_mode",
            "auto_interact": "crawler.browser_fallback.auto_interact",
            "include_frames": "crawler.browser_fallback.include_frames",
            "response_sniff_enabled": "crawler.browser_fallback.response_sniff_enabled",
            "max_candidate_attempts": "crawler.browser_fallback.max_candidate_attempts",
            "click_steps": "crawler.browser_fallback.click_steps",
            "click_selectors": "crawler.browser_fallback.click_selectors",
        }
        for field_name, config_key in fb_field_to_config_key.items():
            val = getattr(browser_fallback, field_name, None)
            if val is not None:
                overrides[config_key] = val

    if resolver_options:
        resolver_field_to_config_key = {
            "mode": "crawler.external_resolver.mode",
            "quality": "crawler.external_resolver.default_quality",
            "max_height": "crawler.external_resolver.default_max_height",
            "allow_separate_av": "crawler.external_resolver.allow_separate_av",
        }
        for field_name, config_key in resolver_field_to_config_key.items():
            value = getattr(resolver_options, field_name, None)
            if value is not None:
                overrides[config_key] = value

    if pagination:
        pag_field_to_config_key = {
            "enabled": "crawler.pagination.enabled",
            "max_pages": "crawler.pagination.max_pages",
        }
        for field_name, config_key in pag_field_to_config_key.items():
            val = getattr(pagination, field_name, None)
            if val is not None:
                overrides[config_key] = val

    if cookies is not None:
        overrides["crawler.request_cookies"] = cookies
        target_hostname = urlparse(target_url).hostname
        if target_hostname:
            overrides["crawler.request_credential_allowed_domains"] = [
                target_hostname
            ]
    elif (
        "crawler.request_cookies" in overrides
        and "crawler.request_credential_allowed_domains" not in overrides
    ):
        target_hostname = urlparse(target_url).hostname
        if target_hostname:
            overrides["crawler.request_credential_allowed_domains"] = [
                target_hostname
            ]
    if dom_selectors is not None:
        overrides["crawler.request_dom_selectors"] = dom_selectors
    if media_filters is not None:
        overrides["crawler.request_media_filters"] = _model_to_dict(media_filters)

    if not overrides:
        return base_config
    return RequestScopedConfig(base_config, overrides)


def _raise_for_blocked_crawl(result: dict) -> None:
    diagnostics = result.get("diagnostics", {})
    if diagnostics.get("status") == "blocked":
        raise HTTPException(
            status_code=400,
            detail={
                "message": diagnostics.get("message") or "Crawler request was blocked by policy.",
                "diagnostics": diagnostics,
            },
        )


def _copy_crawl_assets(crawl_result: dict) -> list:
    return [
        dict(asset)
        for asset in crawl_result.get("assets", [])
        if asset.get("local_path")
    ]


def _attach_asset_identifier(assets: list, local_path: str, field_name: str, identifier) -> None:
    for asset in assets:
        if asset.get("local_path") == local_path:
            asset[field_name] = identifier


def _ordered_assets_for_saved_paths(saved_paths: list, assets: list) -> list:
    if assets:
        path_order = {path: index for index, path in enumerate(saved_paths)}
        return sorted(
            assets,
            key=lambda asset: path_order.get(asset.get("local_path"), len(path_order)),
        )
    return [{"local_path": path} for path in saved_paths]


def _broadcast_crawl_import(last_image_id) -> None:
    if last_image_id is None:
        return
    try:
        from src.api.websocket_manager import WebSocketConnectionManager

        manager = WebSocketConnectionManager()
        manager.broadcast_sync({
            "event": "image_saved",
            "image_id": last_image_id,
            "annotation_type": None,
            "username": "crawler",
        })
    except Exception as ws_err:
        print(f"Warning: Failed to broadcast crawl import: {ws_err}")


def _model_to_dict(model) -> dict:
    if not model:
        return {}
    if hasattr(model, "model_dump"):
        return model.model_dump(exclude_none=True)
    return model.dict(exclude_none=True)


def _build_source_governance(config, source_governance: SourceGovernanceOptions | None = None) -> dict:
    values = _model_to_dict(source_governance)
    default_authorization_status = config.get(
        "crawler.source_governance.default_authorization_status",
        "unknown",
    )
    default_intended_use = config.get(
        "crawler.source_governance.default_intended_use",
        "training_dataset",
    )
    return {
        "authorization_status": values.get("authorization_status") or default_authorization_status,
        "intended_use": values.get("intended_use") or default_intended_use,
        "terms_url": values.get("terms_url") or None,
        "notes": values.get("notes") or None,
    }


def _raise_for_source_governance_policy(config, source_governance: dict) -> None:
    if not config.get(
        "crawler.source_governance.require_known_authorization_for_training",
        False,
    ):
        return

    guarded_intended_uses = set(
        config.get(
            "crawler.source_governance.guarded_intended_uses",
            ["training_dataset"],
        )
    )
    if source_governance.get("intended_use") not in guarded_intended_uses:
        return

    known_authorization_statuses = set(
        config.get(
            "crawler.source_governance.known_authorization_statuses",
            ["permission_granted", "public_domain", "licensed"],
        )
    )
    if source_governance.get("authorization_status") in known_authorization_statuses:
        return

    message = "Training dataset crawl requires a known source authorization."
    raise HTTPException(
        status_code=400,
        detail={
            "message": message,
            "diagnostics": {
                "status": "blocked",
                "stage": "source_governance",
                "message": message,
                "source_governance": source_governance,
            },
        },
    )


def _source_governance_preflight_recommendations(config, source_governance: dict) -> list[dict]:
    if not config.get(
        "crawler.source_governance.require_known_authorization_for_training",
        True,
    ):
        return []

    guarded_intended_uses = set(
        config.get(
            "crawler.source_governance.guarded_intended_uses",
            ["training_dataset"],
        )
    )
    known_authorization_statuses = set(
        config.get(
            "crawler.source_governance.known_authorization_statuses",
            ["permission_granted", "public_domain", "licensed"],
        )
    )
    if (
        source_governance.get("intended_use") in guarded_intended_uses
        and source_governance.get("authorization_status") not in known_authorization_statuses
    ):
        return [
            {
                "level": "blocker",
                "title": "训练用途需要明确授权",
                "message": "当前来源授权状态仍为待确认，不能直接进入训练数据采集。",
                "action": "选择已获授权、公有领域或许可协议允许后再正式采集。",
            }
        ]
    return []


def _attach_source_governance(assets: list, source_governance: dict) -> None:
    for asset in assets:
        asset["source_governance"] = dict(source_governance)


def _register_crawl_assets(
    config,
    db,
    *,
    media_type: str,
    source_page_url: str,
    assets: list[dict[str, Any]],
    workspace_id: str | None,
) -> dict[str, Any]:
    return CrawlAssetRegistrationService(config, db).register(
        media_type=media_type,
        source_page_url=source_page_url,
        assets=assets,
        workspace_id=workspace_id,
    )


def _build_manifest_request_options(
    site_profile: str | None = None,
    credential_profile: str | None = None,
    session_profile: str | None = None,
    browser_fallback: BrowserFallbackOptions | None = None,
    resolver_options: ExternalResolverOptions | None = None,
    pagination: PaginationOptions | None = None,
    media_filters: MediaFilterOptions | None = None,
    source_governance: dict | None = None,
    workspace_id: str | None = None,
) -> dict:
    return {
        "site_profile": site_profile,
        "credential_profile": credential_profile,
        "session_profile": session_profile,
        "browser_fallback": _model_to_dict(browser_fallback),
        "resolver_options": _model_to_dict(resolver_options),
        "pagination": _model_to_dict(pagination),
        "media_filters": _model_to_dict(media_filters),
        "source_governance": source_governance,
        "workspace_id": workspace_id,
    }


def _build_crawl_job_request_options(
    req: CrawlRequest,
    *,
    media_type: str,
    source_governance: dict | None = None,
) -> dict[str, Any]:
    options = _build_manifest_request_options(
        site_profile=req.site_profile,
        credential_profile=req.credential_profile,
        session_profile=req.session_profile,
        browser_fallback=req.browser_fallback,
        resolver_options=req.resolver_options,
        pagination=req.pagination,
        media_filters=req.media_filters,
        source_governance=source_governance,
        workspace_id=req.workspace_id,
    )
    options["media_type"] = media_type
    if isinstance(req, CrawlVideoRequest):
        options["video_processing"] = {
            "auto_extract": req.auto_extract,
            "sample_rate": req.sample_rate,
            "method": req.method,
            "motion_threshold": req.motion_threshold,
            "auto_prelabel": req.auto_prelabel,
            "scene_threshold": req.scene_threshold,
            "auto_caption": req.auto_caption,
            "auto_vqa": req.auto_vqa,
            "has_vqa_question": bool(req.vqa_question),
        }
    return options


def _create_crawl_job(
    db,
    *,
    media_type: str,
    req: CrawlRequest,
    source_governance: dict,
) -> dict[str, Any]:
    return db.create_crawler_job(
        media_type=media_type,
        target_url=req.url,
        request_options=_build_crawl_job_request_options(
            req,
            media_type=media_type,
            source_governance=source_governance,
        ),
        source_governance=source_governance,
    )


def _queue_max_attempts(config) -> int:
    return max(1, int(config.get("crawler.queue.max_attempts", 1)))


def _queue_retry_delay_seconds(config, previous_attempt_count: int) -> float:
    initial_delay = max(
        0.0,
        float(config.get("crawler.queue.retry_initial_delay_seconds", 0.0)),
    )
    backoff_factor = max(
        1.0,
        float(config.get("crawler.queue.retry_backoff_factor", 1.0)),
    )
    return initial_delay * (backoff_factor ** max(0, int(previous_attempt_count or 0)))


def _queue_same_host_cooldown_seconds(config) -> float:
    return max(0.0, float(config.get("crawler.queue.same_host_cooldown_seconds", 0.0)))


def _crawl_job_hostname(crawl_job: dict | None) -> str:
    if not crawl_job:
        return ""
    return (urlparse(crawl_job.get("target_url") or "").hostname or "").lower()


def _defer_same_host_queued_jobs(config, db, crawl_job: dict) -> int:
    cooldown_seconds = _queue_same_host_cooldown_seconds(config)
    if cooldown_seconds <= 0:
        return 0
    host = _crawl_job_hostname(crawl_job)
    if not host:
        return 0
    next_attempt_at = datetime.datetime.utcnow() + datetime.timedelta(seconds=cooldown_seconds)
    return db.defer_queued_crawler_jobs_for_host(
        host,
        next_attempt_at=next_attempt_at,
        exclude_job_id=crawl_job.get("job_id"),
    )


def _create_queued_batch_crawl_job(
    config,
    db,
    *,
    media_type: str,
    req: CrawlRequest,
    source_governance: dict,
    batch_id: str,
    index: int,
    total: int,
) -> dict[str, Any]:
    request_options = _build_crawl_job_request_options(
        req,
        media_type=media_type,
        source_governance=source_governance,
    )
    request_options["batch"] = {
        "batch_id": batch_id,
        "index": index,
        "total": total,
    }
    return db.create_crawler_job(
        media_type=media_type,
        target_url=req.url,
        request_options=request_options,
        source_governance=source_governance,
        status="queued",
        stage="queued",
        message=f"Queued batch crawl item {index}/{total}.",
        max_attempts=_queue_max_attempts(config),
    )


def _job_status_from_diagnostics(diagnostics: dict, saved_count: int) -> str:
    status = diagnostics.get("status")
    if status in {"success", "empty", "blocked", "error"}:
        return status
    return "success" if saved_count > 0 else "empty"


def _complete_crawl_job(
    db,
    crawl_job: dict | None,
    *,
    diagnostics: dict,
    saved_count: int,
    imported_count: int,
    manifest_path: str | None = None,
) -> dict | None:
    if not crawl_job:
        return None
    return db.update_crawler_job(
        crawl_job["job_id"],
        status=_job_status_from_diagnostics(diagnostics, saved_count),
        stage=diagnostics.get("stage") or "download",
        message=diagnostics.get("message"),
        saved_count=saved_count,
        imported_count=imported_count,
        diagnostics=diagnostics,
        manifest_path=manifest_path,
        completed=True,
    )


def _mark_crawl_job_http_error(db, crawl_job: dict | None, exc: HTTPException) -> None:
    if not crawl_job:
        return
    detail = exc.detail if isinstance(exc.detail, dict) else {"message": str(exc.detail)}
    diagnostics = detail.get("diagnostics") or {}
    status = diagnostics.get("status") or ("blocked" if exc.status_code == 400 else "error")
    db.update_crawler_job(
        crawl_job["job_id"],
        status=status,
        stage=diagnostics.get("stage") or "request",
        message=detail.get("message") or str(exc.detail),
        diagnostics=diagnostics,
        completed=True,
    )


def _mark_crawl_job_failure(
    db,
    crawl_job: dict | None,
    *,
    message: str,
    stage: str = "request",
) -> None:
    if not crawl_job:
        return
    diagnostics = {
        "status": "error",
        "stage": stage,
        "message": message,
    }
    db.update_crawler_job(
        crawl_job["job_id"],
        status="error",
        stage=stage,
        message=message,
        diagnostics=diagnostics,
        completed=True,
    )


def _record_queue_runtime_failure(config, db, crawl_job: dict, message: str) -> dict:
    max_attempts = int(crawl_job.get("max_attempts") or _queue_max_attempts(config))
    previous_attempt_count = int(crawl_job.get("attempt_count") or 0)
    retry_delay_seconds = _queue_retry_delay_seconds(config, previous_attempt_count)
    return db.record_crawler_job_failure_with_retry(
        crawl_job["job_id"],
        message=message,
        stage="runtime",
        max_attempts=max_attempts,
        retry_delay_seconds=retry_delay_seconds,
    )


def _build_crawl_job_retry_request(job: dict) -> dict[str, Any]:
    request_options = dict(job.get("request_options") or {})
    media_type = request_options.pop("media_type", None) or job.get("media_type")
    video_processing = request_options.pop("video_processing", None)
    if video_processing:
        request_options["video_processing"] = video_processing
    request_options["source_governance"] = dict(
        request_options.get("source_governance")
        or job.get("source_governance")
        or {}
    )
    return {
        "job_id": job.get("job_id"),
        "url": job.get("target_url"),
        "media_type": media_type,
        "crawl_options": request_options,
    }


def _normalized_batch_urls(urls: list[str], max_urls: int) -> list[str]:
    cleaned: list[str] = []
    seen: set[str] = set()
    for raw_url in urls:
        url = str(raw_url or "").strip()
        if not url:
            continue
        parsed = urlparse(url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise HTTPException(status_code=400, detail=f"Invalid crawl URL: {url}")
        if url in seen:
            continue
        seen.add(url)
        cleaned.append(url)
    if not cleaned:
        raise HTTPException(status_code=400, detail="At least one crawl URL is required.")
    if len(cleaned) > max_urls:
        raise HTTPException(
            status_code=400,
            detail=f"Batch crawl URL count exceeds limit: {max_urls}.",
        )
    return cleaned


def _batch_item_request(req: CrawlBatchRequest, url: str) -> CrawlRequest:
    common = {
        "url": url,
        "site_profile": req.site_profile,
        "credential_profile": req.credential_profile,
        "session_profile": req.session_profile,
        "browser_fallback": req.browser_fallback,
        "resolver_options": req.resolver_options,
        "pagination": req.pagination,
        "cookies": req.cookies,
        "dom_selectors": req.dom_selectors,
        "media_filters": req.media_filters,
        "source_governance": req.source_governance,
        "workspace_id": req.workspace_id,
    }
    if req.media_type.lower() == "video":
        return CrawlVideoRequest(
            **common,
            auto_extract=req.auto_extract,
            sample_rate=req.sample_rate,
            method=req.method,
            motion_threshold=req.motion_threshold,
            auto_prelabel=req.auto_prelabel,
            scene_threshold=req.scene_threshold,
            auto_caption=req.auto_caption,
            auto_vqa=req.auto_vqa,
            vqa_question=req.vqa_question,
        )
    return CrawlRequest(**common)


def _discover_item_request(req: CrawlDiscoverRequest, media_type: str, url: str) -> CrawlRequest:
    common = {
        "url": url,
        "site_profile": req.site_profile,
        "credential_profile": req.credential_profile,
        "session_profile": req.session_profile,
        "browser_fallback": req.browser_fallback,
        "resolver_options": req.resolver_options,
        "pagination": req.pagination,
        "cookies": req.cookies,
        "dom_selectors": req.dom_selectors,
        "media_filters": req.media_filters,
        "source_governance": req.source_governance,
        "workspace_id": req.workspace_id,
    }
    if media_type == "video":
        return CrawlVideoRequest(**common)
    return CrawlRequest(**common)


def _normalized_discovered_urls(
    seed_url: str,
    urls: list[str],
    *,
    max_links: int,
    same_host_only: bool,
) -> list[str]:
    seed_host = (urlparse(seed_url).hostname or "").lower()
    cleaned: list[str] = []
    seen: set[str] = set()
    for raw_url in urls:
        if len(cleaned) >= max_links:
            break
        url = str(raw_url or "").strip()
        if not url:
            continue
        parsed = urlparse(url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            continue
        if same_host_only and (parsed.hostname or "").lower() != seed_host:
            continue
        if url in seen:
            continue
        seen.add(url)
        cleaned.append(url)
    return cleaned


def _write_crawl_manifest(
    config,
    *,
    media_type: str,
    source_page_url: str,
    assets: list,
    diagnostics: dict,
    site_profile: str | None = None,
    credential_profile: str | None = None,
    session_profile: str | None = None,
    browser_fallback: BrowserFallbackOptions | None = None,
    resolver_options: ExternalResolverOptions | None = None,
    pagination: PaginationOptions | None = None,
    media_filters: MediaFilterOptions | None = None,
    source_governance: dict | None = None,
    workspace_id: str | None = None,
) -> str:
    return CrawlManifestWriter(config).write(
        media_type=media_type,
        source_page_url=source_page_url,
        request_options=_build_manifest_request_options(
            site_profile=site_profile,
            credential_profile=credential_profile,
            session_profile=session_profile,
            browser_fallback=browser_fallback,
            resolver_options=resolver_options,
            pagination=pagination,
            media_filters=media_filters,
            source_governance=source_governance,
            workspace_id=workspace_id,
        ),
        assets=assets,
        diagnostics=diagnostics,
    )


@router.get("/crawl-jobs")
async def list_crawl_jobs(
    request: Request,
    limit: int = 20,
    media_type: Optional[str] = None,
    status: Optional[str] = None,
):
    db = get_db(request)
    normalized_status = status.strip().lower() if status else None
    return db.list_crawler_jobs(
        limit=limit,
        media_type=media_type,
        status=normalized_status,
    )


@router.post("/crawl-jobs/retry-batch")
async def retry_crawl_jobs(req: CrawlJobRetryBatchRequest, request: Request):
    config = get_config(request)
    db = get_db(request)
    job_ids = list(dict.fromkeys(job_id.strip() for job_id in req.job_ids if job_id.strip()))
    if not job_ids:
        raise HTTPException(status_code=400, detail="At least one crawler job is required.")

    max_batch_size = int(config.get("crawler.queue.max_batch_retry_jobs"))
    if len(job_ids) > max_batch_size:
        raise HTTPException(
            status_code=400,
            detail=f"A maximum of {max_batch_size} crawler jobs can be requeued at once.",
        )

    result = db.requeue_crawler_jobs(
        job_ids,
        max_attempts=_queue_max_attempts(config),
    )
    if result["missing_job_ids"]:
        raise HTTPException(
            status_code=404,
            detail={
                "message": "One or more crawler jobs were not found.",
                "missing_job_ids": result["missing_job_ids"],
            },
        )
    if result["invalid_jobs"]:
        raise HTTPException(
            status_code=400,
            detail={
                "message": "Only terminal crawler jobs can be requeued.",
                "invalid_jobs": result["invalid_jobs"],
            },
        )
    return {
        "retried_count": len(result["items"]),
        "items": result["items"],
    }


@router.get("/crawl-jobs/{job_id}")
async def get_crawl_job(
    job_id: str,
    request: Request,
    include_retry: bool = False,
):
    db = get_db(request)
    job = db.get_crawler_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Crawler job not found.")
    if include_retry:
        job["retry_request"] = _build_crawl_job_retry_request(job)
    return job


@router.get("/crawl-jobs/{job_id}/retry-request")
async def get_crawl_job_retry_request(job_id: str, request: Request):
    db = get_db(request)
    job = db.get_crawler_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Crawler job not found.")
    return _build_crawl_job_retry_request(job)


@router.post("/crawl-jobs/{job_id}/retry")
async def retry_crawl_job(job_id: str, request: Request):
    config = get_config(request)
    db = get_db(request)
    result = db.requeue_crawler_jobs(
        [job_id],
        max_attempts=_queue_max_attempts(config),
    )
    if result["missing_job_ids"]:
        raise HTTPException(status_code=404, detail="Crawler job not found.")
    if result["invalid_jobs"]:
        raise HTTPException(
            status_code=400,
            detail="Only terminal crawler jobs can be requeued.",
        )
    return result["items"][0]


def _execute_claimed_crawl_job(config, db, crawl_job: dict) -> dict:
    req = _request_from_crawl_job(crawl_job)
    source_governance = _build_source_governance(config, req.source_governance)
    _raise_for_source_governance_policy(config, source_governance)
    if isinstance(req, CrawlVideoRequest):
        return _execute_video_crawl(
            config,
            db,
            req,
            source_governance=source_governance,
            crawl_job=crawl_job,
        )
    return _execute_image_crawl(
        config,
        db,
        req,
        source_governance=source_governance,
        crawl_job=crawl_job,
    )


def _execute_claimed_crawl_job_for_queue(config, db, crawl_job: dict) -> dict:
    try:
        result = _execute_claimed_crawl_job(config, db, crawl_job)
        result["queue_status"] = "success"
        return result
    except HTTPException as e:
        _mark_crawl_job_http_error(db, crawl_job, e)
        detail = e.detail if isinstance(e.detail, dict) else {"message": str(e.detail)}
        return {
            "queue_status": "failed",
            "status_code": e.status_code,
            "error": detail.get("message") or str(e.detail),
            "crawl_job": db.get_crawler_job(crawl_job["job_id"]) or crawl_job,
        }
    except CrawlerSiteProfileError as e:
        _mark_crawl_job_failure(db, crawl_job, message=str(e), stage="site_profile")
        return {
            "queue_status": "failed",
            "status_code": 400,
            "error": str(e),
            "crawl_job": db.get_crawler_job(crawl_job["job_id"]) or crawl_job,
        }
    except CrawlerCredentialProfileError as e:
        _mark_crawl_job_failure(db, crawl_job, message=str(e), stage="credential_profile")
        return {
            "queue_status": "failed",
            "status_code": 400,
            "error": str(e),
            "crawl_job": db.get_crawler_job(crawl_job["job_id"]) or crawl_job,
        }
    except CrawlerSessionVaultError as e:
        _mark_crawl_job_failure(db, crawl_job, message=str(e), stage="session_profile")
        return {
            "queue_status": "failed",
            "status_code": 400,
            "error": str(e),
            "crawl_job": db.get_crawler_job(crawl_job["job_id"]) or crawl_job,
        }
    except ValueError as e:
        _mark_crawl_job_failure(db, crawl_job, message=str(e), stage="validation")
        return {
            "queue_status": "failed",
            "status_code": 400,
            "error": str(e),
            "crawl_job": db.get_crawler_job(crawl_job["job_id"]) or crawl_job,
        }
    except Exception as e:
        updated_job = _record_queue_runtime_failure(config, db, crawl_job, str(e))
        if updated_job.get("status") == "queued":
            return {
                "queue_status": "retry_scheduled",
                "status_code": 500,
                "error": str(e),
                "crawl_job": updated_job,
            }
        return {
            "queue_status": "failed",
            "status_code": 500,
            "error": str(e),
            "crawl_job": updated_job or db.get_crawler_job(crawl_job["job_id"]) or crawl_job,
        }


def _drain_queued_crawl_jobs(
    config,
    db,
    *,
    media_type: Optional[str] = None,
    batch_id: Optional[str] = None,
    limit: Optional[int] = None,
) -> dict:
    normalized_media_type = media_type.strip().lower() if media_type else None
    if normalized_media_type and normalized_media_type not in {"image", "video"}:
        raise HTTPException(status_code=400, detail="media_type must be image or video.")

    configured_limit = int(config.get("crawler.queue.max_drain_jobs", 5))
    requested_limit = int(limit or configured_limit)
    safe_limit = max(1, min(requested_limit, configured_limit))
    results: list[dict] = []
    failed_count = 0

    for _ in range(safe_limit):
        crawl_job = db.claim_next_queued_crawler_job(
            media_type=normalized_media_type,
            batch_id=batch_id,
        )
        if not crawl_job:
            break
        result = _execute_claimed_crawl_job_for_queue(config, db, crawl_job)
        deferred_same_host_count = _defer_same_host_queued_jobs(config, db, crawl_job)
        if deferred_same_host_count:
            result["deferred_same_host_count"] = deferred_same_host_count
        if result.get("queue_status") == "failed":
            failed_count += 1
        results.append(result)

    return {
        "status": "completed",
        "executed_count": len(results),
        "failed_count": failed_count,
        "limit": safe_limit,
        "media_type": normalized_media_type,
        "batch_id": batch_id,
        "results": results,
    }


def _get_crawler_queue_worker(request: Request) -> CrawlerQueueWorker:
    worker = getattr(request.app.state, "crawler_queue_worker", None)
    if worker is None:
        worker = CrawlerQueueWorker()
        request.app.state.crawler_queue_worker = worker
    return worker


@router.post("/crawl-jobs/execute-next")
async def execute_next_crawl_job(
    request: Request,
    media_type: Optional[str] = None,
    batch_id: Optional[str] = None,
):
    config = get_config(request)
    db = get_db(request)
    normalized_media_type = media_type.strip().lower() if media_type else None
    if normalized_media_type and normalized_media_type not in {"image", "video"}:
        raise HTTPException(status_code=400, detail="media_type must be image or video.")

    crawl_job = db.claim_next_queued_crawler_job(
        media_type=normalized_media_type,
        batch_id=batch_id,
    )
    if not crawl_job:
        raise HTTPException(status_code=404, detail="No queued crawler job is available.")

    try:
        return _execute_claimed_crawl_job(config, db, crawl_job)
    except HTTPException as e:
        _mark_crawl_job_http_error(db, crawl_job, e)
        raise
    except CrawlerSiteProfileError as e:
        _mark_crawl_job_failure(db, crawl_job, message=str(e), stage="site_profile")
        raise HTTPException(status_code=400, detail=str(e)) from e
    except CrawlerCredentialProfileError as e:
        _mark_crawl_job_failure(db, crawl_job, message=str(e), stage="credential_profile")
        raise HTTPException(status_code=400, detail=str(e)) from e
    except CrawlerSessionVaultError as e:
        _mark_crawl_job_failure(db, crawl_job, message=str(e), stage="session_profile")
        raise HTTPException(status_code=400, detail=str(e)) from e
    except AssetNotFoundError as e:
        _mark_crawl_job_failure(db, crawl_job, message=str(e), stage="asset_catalog")
        raise HTTPException(status_code=404, detail=str(e)) from e
    except AssetConflictError as e:
        _mark_crawl_job_failure(db, crawl_job, message=str(e), stage="asset_catalog")
        raise HTTPException(status_code=409, detail=str(e)) from e
    except AssetValidationError as e:
        _mark_crawl_job_failure(db, crawl_job, message=str(e), stage="asset_catalog")
        raise HTTPException(status_code=400, detail=str(e)) from e
    except ValueError as e:
        _mark_crawl_job_failure(db, crawl_job, message=str(e), stage="validation")
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:
        _mark_crawl_job_failure(db, crawl_job, message=str(e), stage="runtime")
        raise HTTPException(status_code=500, detail=f"Crawl job execution failed: {str(e)}")


@router.post("/crawl-jobs/execute-queued")
async def execute_queued_crawl_jobs(
    request: Request,
    media_type: Optional[str] = None,
    batch_id: Optional[str] = None,
    limit: Optional[int] = None,
):
    config = get_config(request)
    db = get_db(request)
    return _drain_queued_crawl_jobs(
        config,
        db,
        media_type=media_type,
        batch_id=batch_id,
        limit=limit,
    )


@router.post("/crawl-jobs/queue-worker/start")
async def start_crawler_queue_worker(
    request: Request,
    media_type: Optional[str] = None,
    batch_id: Optional[str] = None,
    limit: Optional[int] = None,
    poll_interval_seconds: Optional[float] = None,
):
    config = get_config(request)
    db = get_db(request)
    worker = _get_crawler_queue_worker(request)
    normalized_media_type = media_type.strip().lower() if media_type else None
    if normalized_media_type and normalized_media_type not in {"image", "video"}:
        raise HTTPException(status_code=400, detail="media_type must be image or video.")
    configured_limit = int(config.get("crawler.queue.max_drain_jobs", 5))
    safe_limit = max(1, min(int(limit or 1), configured_limit))
    poll_interval = float(
        poll_interval_seconds
        if poll_interval_seconds is not None
        else config.get("crawler.queue.worker_poll_interval_seconds", 2.0)
    )

    def drain_once(*, media_type=None, batch_id=None, limit=None):
        return _drain_queued_crawl_jobs(
            config,
            db,
            media_type=media_type,
            batch_id=batch_id,
            limit=limit,
        )

    return worker.start(
        drain_once,
        media_type=normalized_media_type,
        batch_id=batch_id,
        limit=safe_limit,
        poll_interval_seconds=poll_interval,
    )


@router.get("/crawl-jobs/queue-worker/status")
async def get_crawler_queue_worker_status(request: Request):
    return _get_crawler_queue_worker(request).status()


@router.post("/crawl-jobs/queue-worker/stop")
async def stop_crawler_queue_worker(request: Request):
    return _get_crawler_queue_worker(request).stop()


@router.post("/crawl-jobs/{job_id}/cancel")
async def cancel_crawl_job(job_id: str, request: Request):
    db = get_db(request)
    crawl_job = db.get_crawler_job(job_id)
    if not crawl_job:
        raise HTTPException(status_code=404, detail="Crawler job not found.")
    if crawl_job.get("status") != "queued":
        raise HTTPException(
            status_code=400,
            detail="Only queued crawler jobs can be canceled before execution.",
        )
    canceled_job = db.cancel_crawler_job(job_id)
    if not canceled_job:
        raise HTTPException(status_code=404, detail="Crawler job not found.")
    return canceled_job


@router.post("/crawl-jobs/{job_id}/execute")
async def execute_crawl_job(job_id: str, request: Request):
    config = get_config(request)
    db = get_db(request)
    crawl_job = db.get_crawler_job(job_id)
    if not crawl_job:
        raise HTTPException(status_code=404, detail="Crawler job not found.")
    if crawl_job.get("status") != "queued":
        raise HTTPException(
            status_code=400,
            detail="Only queued crawler jobs can be executed from the queue.",
        )

    try:
        crawl_job = db.update_crawler_job(
            job_id,
            status="running",
            stage="request",
            message="Executing queued crawler job.",
        )
        return _execute_claimed_crawl_job(config, db, crawl_job)
    except HTTPException as e:
        _mark_crawl_job_http_error(db, crawl_job, e)
        raise
    except CrawlerSiteProfileError as e:
        _mark_crawl_job_failure(db, crawl_job, message=str(e), stage="site_profile")
        raise HTTPException(status_code=400, detail=str(e)) from e
    except CrawlerCredentialProfileError as e:
        _mark_crawl_job_failure(db, crawl_job, message=str(e), stage="credential_profile")
        raise HTTPException(status_code=400, detail=str(e)) from e
    except CrawlerSessionVaultError as e:
        _mark_crawl_job_failure(db, crawl_job, message=str(e), stage="session_profile")
        raise HTTPException(status_code=400, detail=str(e)) from e
    except ValueError as e:
        _mark_crawl_job_failure(db, crawl_job, message=str(e), stage="validation")
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:
        _mark_crawl_job_failure(db, crawl_job, message=str(e), stage="runtime")
        raise HTTPException(status_code=500, detail=f"Crawl job execution failed: {str(e)}")


@router.post("/crawl-batch")
async def create_crawl_batch(req: CrawlBatchRequest, request: Request):
    config = get_config(request)
    db = get_db(request)
    media_type = (req.media_type or "image").strip().lower()
    if media_type not in {"image", "video"}:
        raise HTTPException(status_code=400, detail="media_type must be image or video.")

    max_urls = int(config.get("crawler.batch.max_urls", 50))
    urls = _normalized_batch_urls(req.urls, max_urls)
    source_governance = _build_source_governance(config, req.source_governance)
    _raise_for_source_governance_policy(config, source_governance)
    item_requests = [_batch_item_request(req, url) for url in urls]

    try:
        for item_req in item_requests:
            _build_crawler_config(
                config,
                target_url=item_req.url,
                db=db,
                site_profile=item_req.site_profile,
                credential_profile=item_req.credential_profile,
                session_profile=item_req.session_profile,
                browser_fallback=item_req.browser_fallback,
                resolver_options=item_req.resolver_options,
                pagination=item_req.pagination,
                cookies=item_req.cookies,
                dom_selectors=item_req.dom_selectors,
                media_filters=item_req.media_filters,
            )
    except (
        CrawlerCredentialProfileError,
        CrawlerSessionVaultError,
        CrawlerSiteProfileError,
    ) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    batch_id = f"batch_{uuid.uuid4().hex[:16]}"
    jobs = [
        _create_queued_batch_crawl_job(
            config,
            db,
            media_type=media_type,
            req=item_req,
            source_governance=source_governance,
            batch_id=batch_id,
            index=index,
            total=len(item_requests),
        )
        for index, item_req in enumerate(item_requests, start=1)
    ]
    return {
        "status": "queued",
        "batch_id": batch_id,
        "media_type": media_type,
        "queued_count": len(jobs),
        "jobs": jobs,
    }


@router.post("/crawl-preflight")
async def crawl_preflight(req: CrawlPreflightRequest, request: Request):
    """
    轻量站点预检：只探测页面能力和合规风险，不下载媒体、不写入业务库。
    """
    config = get_config(request)
    db = get_db(request)

    try:
        source_governance = _build_source_governance(config, req.source_governance)
        runtime_config = _build_crawler_config(
            config,
            target_url=req.url,
            db=db,
            site_profile=req.site_profile,
            credential_profile=req.credential_profile,
            session_profile=req.session_profile,
            browser_fallback=req.browser_fallback,
            resolver_options=req.resolver_options,
            pagination=req.pagination,
            cookies=req.cookies,
            dom_selectors=req.dom_selectors,
            media_filters=req.media_filters,
        )
        preflight = SiteCapabilityAnalyzer(runtime_config).analyze(
            req.url,
            media_type=req.media_type or "image",
        )
        governance_recommendations = _source_governance_preflight_recommendations(
            config,
            source_governance,
        )
        preflight["source_governance"] = source_governance
        _attach_applied_site_profile(preflight, runtime_config)
        if governance_recommendations:
            preflight["recommendations"] = [
                *governance_recommendations,
                *preflight.get("recommendations", []),
            ]
            preflight["status"] = "blocked"
        if req.site_profile:
            preflight["requested_site_profile"] = req.site_profile
        if req.credential_profile:
            preflight["credential_profile"] = req.credential_profile
        if req.session_profile:
            preflight["session_profile"] = req.session_profile
        return preflight
    except CrawlerSiteProfileError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except CrawlerCredentialProfileError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except CrawlerSessionVaultError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Crawl preflight failed: {str(e)}")


@router.post("/crawl-discover")
async def crawl_discover(req: CrawlDiscoverRequest, request: Request):
    """
    从种子页面发现同站链接并创建采集队列任务，不直接下载媒体。
    """
    config = get_config(request)
    db = get_db(request)
    media_type = (req.media_type or "image").strip().lower()
    if media_type not in {"image", "video"}:
        raise HTTPException(status_code=400, detail="media_type must be image or video.")

    max_configured_links = int(config.get("crawler.discovery.max_links", 20))
    requested_max_links = int(req.max_links or max_configured_links)
    safe_max_links = max(1, min(requested_max_links, max_configured_links))
    source_governance = _build_source_governance(config, req.source_governance)
    _raise_for_source_governance_policy(config, source_governance)

    try:
        runtime_config = _build_crawler_config(
            config,
            target_url=req.url,
            db=db,
            site_profile=req.site_profile,
            credential_profile=req.credential_profile,
            session_profile=req.session_profile,
            browser_fallback=req.browser_fallback,
            resolver_options=req.resolver_options,
            pagination=req.pagination,
            cookies=req.cookies,
            dom_selectors=req.dom_selectors,
            media_filters=req.media_filters,
        )
        discovery = SiteCapabilityAnalyzer(runtime_config).discover_links(
            req.url,
            max_links=safe_max_links,
            same_host_only=req.same_host_only,
            include_seed=req.include_seed,
        )
        discovery["source_governance"] = source_governance
        _attach_applied_site_profile(discovery, runtime_config)
        if discovery.get("status") == "blocked":
            return discovery

        discovered_urls = _normalized_discovered_urls(
            req.url,
            discovery.get("links", []),
            max_links=safe_max_links,
            same_host_only=req.same_host_only,
        )
        if not discovered_urls:
            return {
                **discovery,
                "status": "empty",
                "media_type": media_type,
                "queued_count": 0,
                "discovered_count": 0,
                "jobs": [],
            }

        batch_id = f"discover_{uuid.uuid4().hex[:16]}"
        item_requests = [
            _discover_item_request(req, media_type, url)
            for url in discovered_urls
        ]
        jobs = [
            _create_queued_batch_crawl_job(
                config,
                db,
                media_type=media_type,
                req=item_req,
                source_governance=source_governance,
                batch_id=batch_id,
                index=index,
                total=len(item_requests),
            )
            for index, item_req in enumerate(item_requests, start=1)
        ]
        return {
            **discovery,
            "status": "queued",
            "stage": "link_discovery",
            "batch_id": batch_id,
            "media_type": media_type,
            "links": discovered_urls,
            "queued_count": len(jobs),
            "discovered_count": len(discovered_urls),
            "jobs": jobs,
        }
    except CrawlerSiteProfileError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except CrawlerCredentialProfileError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except CrawlerSessionVaultError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Crawl discovery failed: {str(e)}")


def _request_from_crawl_job(job: dict) -> CrawlRequest:
    retry_request = _build_crawl_job_retry_request(job)
    media_type = (retry_request.get("media_type") or "image").lower()
    crawl_options = dict(retry_request.get("crawl_options") or {})
    crawl_options.pop("batch", None)
    video_processing = crawl_options.pop("video_processing", None) or {}
    if media_type == "video":
        return CrawlVideoRequest(
            url=retry_request.get("url"),
            **crawl_options,
            auto_extract=video_processing.get("auto_extract", False),
            sample_rate=video_processing.get("sample_rate", 1.0),
            method=video_processing.get("method", "fps"),
            motion_threshold=video_processing.get("motion_threshold", 5.0),
            auto_prelabel=video_processing.get("auto_prelabel", True),
            scene_threshold=video_processing.get("scene_threshold", 0.5),
            auto_caption=video_processing.get("auto_caption", False),
            auto_vqa=video_processing.get("auto_vqa", False),
        )
    return CrawlRequest(url=retry_request.get("url"), **crawl_options)


def _execute_image_crawl(
    config,
    db,
    req: CrawlRequest,
    *,
    source_governance: dict,
    crawl_job: dict | None,
) -> dict:
    runtime_config = _build_crawler_config(
        config,
        target_url=req.url,
        db=db,
        site_profile=req.site_profile,
        credential_profile=req.credential_profile,
        session_profile=req.session_profile,
        browser_fallback=req.browser_fallback,
        resolver_options=req.resolver_options,
        pagination=req.pagination,
        cookies=req.cookies,
        dom_selectors=req.dom_selectors,
        media_filters=req.media_filters,
    )
    crawler = GeneralImageCrawler(runtime_config)
    crawl_result = _run_crawler_with_diagnostics(crawler, req.url)
    _raise_for_blocked_crawl(crawl_result)
    saved_paths = crawl_result["saved_paths"]
    assets = _copy_crawl_assets(crawl_result)
    diagnostics = crawl_result.get("diagnostics", {})
    if req.site_profile:
        diagnostics["site_profile"] = req.site_profile
    _attach_applied_site_profile(diagnostics, runtime_config)
    if req.credential_profile:
        diagnostics["credential_profile"] = req.credential_profile
    if req.session_profile:
        diagnostics["session_profile"] = req.session_profile
    diagnostics["source_governance"] = source_governance
    _attach_source_governance(assets, source_governance)
    ordered_assets = _ordered_assets_for_saved_paths(saved_paths, assets)
    _attach_source_governance(ordered_assets, source_governance)
    asset_catalog = _register_crawl_assets(
        config,
        db,
        media_type="image",
        source_page_url=req.url,
        assets=ordered_assets,
        workspace_id=req.workspace_id,
    )
    diagnostics["asset_catalog"] = asset_catalog

    imported_count = 0
    last_image_id = None
    for path in saved_paths:
        filename = os.path.basename(path)
        image_id = db.add_image(filename, path)
        if image_id != -1:
            imported_count += 1
            last_image_id = image_id
            _attach_asset_identifier(ordered_assets, path, "image_id", image_id)

    if imported_count > 0 and last_image_id is not None:
        _broadcast_crawl_import(last_image_id)

    manifest_path = _write_crawl_manifest(
        config,
        media_type="image",
        source_page_url=req.url,
        site_profile=req.site_profile,
        credential_profile=req.credential_profile,
        session_profile=req.session_profile,
        browser_fallback=req.browser_fallback,
        resolver_options=req.resolver_options,
        pagination=req.pagination,
        media_filters=req.media_filters,
        source_governance=source_governance,
        workspace_id=req.workspace_id,
        assets=ordered_assets,
        diagnostics=diagnostics,
    )
    crawl_job = _complete_crawl_job(
        db,
        crawl_job,
        diagnostics=diagnostics,
        saved_count=len(saved_paths),
        imported_count=imported_count,
        manifest_path=manifest_path,
    )

    return {
        "status": "success",
        "crawled_count": len(saved_paths),
        "imported_count": imported_count,
        "assets": ordered_assets,
        "asset_catalog": asset_catalog,
        "diagnostics": diagnostics,
        "manifest_path": manifest_path,
        "crawl_job": crawl_job,
    }


def _execute_video_crawl(
    config,
    db,
    req: CrawlVideoRequest,
    *,
    source_governance: dict,
    crawl_job: dict | None,
) -> dict:
    runtime_config = _build_crawler_config(
        config,
        target_url=req.url,
        db=db,
        site_profile=req.site_profile,
        credential_profile=req.credential_profile,
        session_profile=req.session_profile,
        browser_fallback=req.browser_fallback,
        resolver_options=req.resolver_options,
        pagination=req.pagination,
        cookies=req.cookies,
        dom_selectors=req.dom_selectors,
        media_filters=req.media_filters,
    )
    crawler = GeneralVideoCrawler(runtime_config)
    crawl_result = _run_crawler_with_diagnostics(crawler, req.url)
    _raise_for_blocked_crawl(crawl_result)
    saved_paths = crawl_result["saved_paths"]
    diagnostics = crawl_result.get("diagnostics", {})
    if req.site_profile:
        diagnostics["site_profile"] = req.site_profile
    _attach_applied_site_profile(diagnostics, runtime_config)
    if req.credential_profile:
        diagnostics["credential_profile"] = req.credential_profile
    if req.session_profile:
        diagnostics["session_profile"] = req.session_profile
    diagnostics["source_governance"] = source_governance

    assets = _copy_crawl_assets(crawl_result)
    _attach_source_governance(assets, source_governance)
    ordered_assets = _ordered_assets_for_saved_paths(saved_paths, assets)
    _attach_source_governance(ordered_assets, source_governance)
    asset_catalog = _register_crawl_assets(
        config,
        db,
        media_type="video",
        source_page_url=req.url,
        assets=ordered_assets,
        workspace_id=req.workspace_id,
    )
    diagnostics["asset_catalog"] = asset_catalog
    imported_count = 0
    for path in saved_paths:
        task_id = f"crawl_{uuid.uuid4().hex[:16]}"
        session = db.Session()
        try:
            from src.db.models import VideoTaskModel
            existing = session.query(VideoTaskModel).filter_by(video_path=path).first()
            if not existing:
                new_task = VideoTaskModel(
                    task_id=task_id,
                    video_path=path,
                    status='completed',
                    progress=100,
                    message=f"Downloaded from crawler: {req.url}"
                )
                session.add(new_task)
                session.commit()
                if req.auto_extract:
                    try:
                        from src.processor.video_queue import VideoImportQueueManager
                        import_manager = VideoImportQueueManager(config, db)
                        raw_dir = config.get("storage.raw_data_dir", "data/raw")
                        os.makedirs(raw_dir, exist_ok=True)

                        import_manager.enqueue_task(
                            video_path=path,
                            sample_rate=req.sample_rate,
                            method=req.method,
                            motion_threshold=req.motion_threshold,
                            raw_dir=raw_dir,
                            max_extract_limit=200,
                            auto_prelabel=req.auto_prelabel,
                            scene_threshold=req.scene_threshold,
                            auto_caption=req.auto_caption,
                            auto_vqa=req.auto_vqa,
                            vqa_question=req.vqa_question
                        )
                    except Exception as pipe_err:
                        print(f"Pipeline automation error: failed to auto extract video: {pipe_err}")
                imported_count += 1
                _attach_asset_identifier(ordered_assets, path, "video_task_id", task_id)
            else:
                _attach_asset_identifier(
                    ordered_assets,
                    path,
                    "video_task_id",
                    existing.task_id,
                )
        except Exception as db_err:
            session.rollback()
            print(f"Error persisting crawled video to database: {db_err}")
        finally:
            db.Session.remove()

    manifest_path = _write_crawl_manifest(
        config,
        media_type="video",
        source_page_url=req.url,
        site_profile=req.site_profile,
        credential_profile=req.credential_profile,
        session_profile=req.session_profile,
        browser_fallback=req.browser_fallback,
        resolver_options=req.resolver_options,
        pagination=req.pagination,
        media_filters=req.media_filters,
        source_governance=source_governance,
        workspace_id=req.workspace_id,
        assets=ordered_assets,
        diagnostics=diagnostics,
    )
    crawl_job = _complete_crawl_job(
        db,
        crawl_job,
        diagnostics=diagnostics,
        saved_count=len(saved_paths),
        imported_count=imported_count,
        manifest_path=manifest_path,
    )

    return {
        "status": "success",
        "crawled_count": len(saved_paths),
        "imported_count": imported_count,
        "saved_paths": saved_paths,
        "assets": ordered_assets,
        "asset_catalog": asset_catalog,
        "diagnostics": diagnostics,
        "manifest_path": manifest_path,
        "crawl_job": crawl_job,
    }


@router.post("/crawl")
async def crawl_images(req: CrawlRequest, request: Request):
    """
    即时网页图片爬虫接口
    """
    config = get_config(request)
    db = get_db(request)
    crawl_job = None

    try:
        source_governance = _build_source_governance(config, req.source_governance)
        crawl_job = _create_crawl_job(
            db,
            media_type="image",
            req=req,
            source_governance=source_governance,
        )
        _raise_for_source_governance_policy(config, source_governance)
        return _execute_image_crawl(
            config,
            db,
            req,
            source_governance=source_governance,
            crawl_job=crawl_job,
        )
    except HTTPException as e:
        _mark_crawl_job_http_error(db, crawl_job, e)
        raise
    except CrawlerSiteProfileError as e:
        _mark_crawl_job_failure(db, crawl_job, message=str(e), stage="site_profile")
        raise HTTPException(status_code=400, detail=str(e)) from e
    except CrawlerCredentialProfileError as e:
        _mark_crawl_job_failure(db, crawl_job, message=str(e), stage="credential_profile")
        raise HTTPException(status_code=400, detail=str(e)) from e
    except CrawlerSessionVaultError as e:
        _mark_crawl_job_failure(db, crawl_job, message=str(e), stage="session_profile")
        raise HTTPException(status_code=400, detail=str(e)) from e
    except AssetNotFoundError as e:
        _mark_crawl_job_failure(db, crawl_job, message=str(e), stage="asset_catalog")
        raise HTTPException(status_code=404, detail=str(e)) from e
    except AssetConflictError as e:
        _mark_crawl_job_failure(db, crawl_job, message=str(e), stage="asset_catalog")
        raise HTTPException(status_code=409, detail=str(e)) from e
    except AssetValidationError as e:
        _mark_crawl_job_failure(db, crawl_job, message=str(e), stage="asset_catalog")
        raise HTTPException(status_code=400, detail=str(e)) from e
    except ValueError as e:
        _mark_crawl_job_failure(db, crawl_job, message=str(e), stage="validation")
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:
        _mark_crawl_job_failure(db, crawl_job, message=str(e), stage="runtime")
        raise HTTPException(status_code=500, detail=f"Crawl task failed: {str(e)}")


@router.post("/crawl-video")
async def crawl_videos(req: CrawlVideoRequest, request: Request):
    """
    网页视频爬虫接口
    """
    config = get_config(request)
    db = get_db(request)
    crawl_job = None
    try:
        source_governance = _build_source_governance(config, req.source_governance)
        crawl_job = _create_crawl_job(
            db,
            media_type="video",
            req=req,
            source_governance=source_governance,
        )
        _raise_for_source_governance_policy(config, source_governance)
        return _execute_video_crawl(
            config,
            db,
            req,
            source_governance=source_governance,
            crawl_job=crawl_job,
        )
    except HTTPException as e:
        _mark_crawl_job_http_error(db, crawl_job, e)
        raise
    except CrawlerSiteProfileError as e:
        _mark_crawl_job_failure(db, crawl_job, message=str(e), stage="site_profile")
        raise HTTPException(status_code=400, detail=str(e)) from e
    except CrawlerCredentialProfileError as e:
        _mark_crawl_job_failure(db, crawl_job, message=str(e), stage="credential_profile")
        raise HTTPException(status_code=400, detail=str(e)) from e
    except CrawlerSessionVaultError as e:
        _mark_crawl_job_failure(db, crawl_job, message=str(e), stage="session_profile")
        raise HTTPException(status_code=400, detail=str(e)) from e
    except AssetNotFoundError as e:
        _mark_crawl_job_failure(db, crawl_job, message=str(e), stage="asset_catalog")
        raise HTTPException(status_code=404, detail=str(e)) from e
    except AssetConflictError as e:
        _mark_crawl_job_failure(db, crawl_job, message=str(e), stage="asset_catalog")
        raise HTTPException(status_code=409, detail=str(e)) from e
    except AssetValidationError as e:
        _mark_crawl_job_failure(db, crawl_job, message=str(e), stage="asset_catalog")
        raise HTTPException(status_code=400, detail=str(e)) from e
    except ValueError as e:
        _mark_crawl_job_failure(db, crawl_job, message=str(e), stage="validation")
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:
        _mark_crawl_job_failure(db, crawl_job, message=str(e), stage="runtime")
        raise HTTPException(status_code=500, detail=f"Crawl video task failed: {str(e)}")
